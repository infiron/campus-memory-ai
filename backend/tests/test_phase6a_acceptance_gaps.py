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
