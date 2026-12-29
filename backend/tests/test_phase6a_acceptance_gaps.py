from sqlalchemy import func, select

from app.database import SessionLocal
from app.models import Feedback, SourceRecord
from test_experience_timeliness import create_draft
from test_search_pagination import SEARCH, TERM, catalog


def test_feedback_target_and_owner_boundaries(client, tokens, catalog):
    owner, reader, reviewer, admin = (
        tokens(name) for name in ("contributor_demo", "reader_demo", "reviewer_demo", "admin_demo")
    )
    seeded = next(item for item in client.get("/api/courses").json() if item["name"] == "线性代数")
    draft = create_draft(client, owner, course_id=seeded["id"])
    private_answer = client.post("/api/qa", headers=owner, json={"question": "复核私有回答？"})
    assert private_answer.status_code == 200
    answer_id = private_answer.json()["answer_id"]
    course, _ = catalog
    with SessionLocal() as db:
        withdrawn = db.scalar(select(SourceRecord.id).where(
            SourceRecord.course_id == course, SourceRecord.status == "withdrawn"
        ))
    assert withdrawn is not None

    def count():
        with SessionLocal() as db:
            return db.scalar(select(func.count(Feedback.id)))

    def report(role, kind, target):
        return client.post("/api/feedback", headers=role, json={
            "target_type": kind, "target_id": target, "category": "incorrect",
            "description": "合成验收：请复查该记录的原始内容。",
        })

    before = count()
    for kind in ("answer", "experience", "source"):
        for role in (owner, reader, reviewer, admin):
            assert report(role, kind, 2147483647).status_code == 404
    for role in (reader, reviewer, admin):
        assert report(role, "answer", answer_id).status_code == 404
    assert report(reader, "experience", draft["id"]).status_code == 404
    assert report(reader, "source", withdrawn).status_code == 404
    assert report(None, "experience", draft["id"]).status_code == 401
    assert count() == before

    first = report(owner, "experience", draft["id"])
    second = report(owner, "answer", answer_id)
    assert first.status_code == second.status_code == 200
    assert first.json()["feedback_code"] != second.json()["feedback_code"]
    ids = {first.json()["feedback_id"], second.json()["feedback_id"]}
    assert len(ids) == 2 and count() == before + 2
    for role in (owner, reviewer, admin):
        visible = {item["id"] for item in client.get("/api/feedback", headers=role).json()["results"]}
        assert ids <= visible
    assert not ids.intersection(item["id"] for item in client.get("/api/feedback", headers=reader).json()["results"])


def test_search_bilingual_trimmed_and_blank_queries(client, catalog):
    course, ids = catalog
    params = {"course_id": course, "term": TERM}

    def lookup(**query):
        response = client.get(SEARCH, params=params | query)
        assert response.status_code == 200
        return response.json()

    assert lookup() == lookup(q="   ")
    for query in (" PAGEPROOF ", " 2026秋 ", "PAGEPROOF 2026秋"):
        result = lookup(q=query)
        assert result["total"] == len(ids)
        assert {row["id"] for row in result["results"]} <= set(ids)
    assert lookup(q="未匹配的罕见字词")["results"] == []


def test_qa_rejects_invalid_payload_before_retrieval_or_save(client, tokens, monkeypatch):
    from app import main
    from app.models import AnswerRecord

    async def unexpected(*args, **kwargs):
        raise AssertionError("Invalid input reached retrieval")

    monkeypatch.setattr(main, "retrieve_evidence", unexpected)
    reader = tokens("reader_demo")
    with SessionLocal() as db:
        before = db.scalar(select(func.count(AnswerRecord.id)))
    for payload in (
        {"question": "   "},
        {"question": "题" * 2001},
        {"question": "如何复习矩阵运算？", "course_id": 0},
        {"question": "如何复习矩阵运算？", "course_id": 2147483647},
    ):
        response = client.post("/api/qa", headers=reader, json=payload)
        assert response.status_code in (404, 422), response.text
    with SessionLocal() as db:
        assert db.scalar(select(func.count(AnswerRecord.id))) == before


def test_audit_recent_limit_scope_and_roles(client, tokens):
    from app.models import OperationLog

    admin = tokens("admin_demo")
    path = "/api/admin/logs"
    for role, status in ((None, 401), ("reader_demo", 403), ("contributor_demo", 403), ("reviewer_demo", 403)):
        assert client.get(path, headers=tokens(role) if role else {}).status_code == status

    with SessionLocal.begin() as db:
        entries = [
            OperationLog(action="acceptance.scope", target_type="system_setting", target_id="phase6a_cap")
            for _ in range(101)
        ]
        db.add_all(entries)
        db.flush()
        ids = [entry.id for entry in reversed(entries)]

    scope = {"target_type": "system_setting", "target_id": "phase6a_cap"}
    try:
        response = client.get(path, headers=admin, params=scope)
        assert response.status_code == 200
        payload = response.json()
        assert payload["limit"] == 100 and payload["has_more"]["operation_logs"]
        assert [item["id"] for item in payload["operation_logs"]] == ids[:100]
        response = client.get(path, headers=admin, params=scope | {"limit": 500})
        assert response.status_code == 200
        assert not response.json()["has_more"]["operation_logs"]
        assert [item["id"] for item in response.json()["operation_logs"]] == ids
        denied = client.get(path, headers=admin, params=scope | {"limit": 501})
        assert denied.status_code == 422
        assert any(error["loc"] == ["query", "limit"] for error in denied.json()["detail"])
    finally:
        from sqlalchemy import delete

        with SessionLocal.begin() as db:
            db.execute(delete(OperationLog).where(OperationLog.id.in_(ids)))


def test_extraction_sends_only_draft_inputs_and_preserves_original(client, tokens, monkeypatch):
    import json

    from app.models import Experience
    from app.services import ai

    course = next(item for item in client.get("/api/courses").json() if item["name"] == "线性代数")
    owner = tokens("contributor_demo")
    raw = "复习时用蓝色卡片整理例题。"
    retained = {"difficulty": "未提及", "assignments": "未提及", "assessment": "未提及", "advice": raw}
    outbound = []

    async def capture(messages, *, temperature):
        assert temperature == 0
        outbound.append(json.loads(messages[1]["content"]))
        return json.dumps(retained if len(outbound) == 1 else retained | {"advice": "虚构的项目要求。"})

    monkeypatch.setattr(ai, "_chat", capture)
    for mode in ("configured-model", "rule-fallback"):
        draft = create_draft(client, owner, course_id=course["id"], raw_text=raw)
        with SessionLocal() as db:
            row = db.get(Experience, draft["id"])
            assert row.original_raw_text == row.raw_text == raw
            assert row.ai_mode == mode
            assert row.advice != "虚构的项目要求。"
            if mode == "configured-model":
                assert row.advice == raw
    assert outbound == [{"课程": "线性代数", "学期": "2026秋", "原文": raw}] * 2
