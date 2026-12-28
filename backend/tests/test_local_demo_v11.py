from dataclasses import replace
import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from conftest import SYNTHETIC_PROOF
from sqlalchemy import select

from app.database import SessionLocal
from app.models import OperationLog

from app.services import ai, llm, retrieval


def test_embedding_receives_only_eligible_excerpt(monkeypatch):
    base = dict(status="active", permission="abstract_allowed", duplicate_of_id=None, url="",
                link_status="verified", experience_id=None, experience=None, course_id=1,
                course=SimpleNamespace(active=True),
                school="BIT", term="2026秋", title="课程", course_name="测试",
                content_excerpt="复习时建议先整理笔记", unresolved_conflict=False, claim_review=None, claim_group="合成复习")
    overrides = [
        {}, {"status": "withdrawn"}, {"permission": "link_only"}, {"permission": "prohibited"},
        {"permission": "pending"}, {"school": "Other"}, {"school": ""}, {"course_id": 2},
        {"url": "https://example.org", "link_status": "invalid"}, {"duplicate_of_id": 1},
        {"experience_id": 41, "experience": SimpleNamespace(status="draft", raw_text="不公开的原文")},
        {"term": "2026春"},
        {"experience_id": 42, "experience": SimpleNamespace(status="published", course=SimpleNamespace(active=True), raw_text="未获准进入模型的全文")},
        {"term": "", "content_excerpt": "复习时可按章节整理笔记，学期未知。"},
        {"url": "https://example.invalid/pending", "link_status": "unchecked"},
        {"url": "https://example.invalid/demo", "link_status": "demo_placeholder"},
        {"url": "https://example.invalid/verified", "link_status": "verified"},
        {"course": SimpleNamespace(active=False)},
    ]
    candidates = [SimpleNamespace(**(base | kw | {"id": i})) for i, kw in enumerate(overrides, 1)]
    requests = []

    async def capture(question, inputs):
        requests.extend(inputs)
        return {}

    monkeypatch.setattr(retrieval, "_query_base", lambda *a, **kw: candidates)
    monkeypatch.setattr(retrieval, "_course_school", lambda *a: "BIT")
    monkeypatch.setattr(retrieval, "semantic_similarity_map", capture)
    monkeypatch.setattr(retrieval, "source_dict", lambda db, src, **kwargs: {"id": src.id, "score": 80})
    result = asyncio.run(retrieval.retrieve_evidence(None, "怎么复习", 1, "2026秋"))
    assert requests == [(1, base["content_excerpt"]), (13, base["content_excerpt"]),
                        (14, overrides[13]["content_excerpt"]), (17, base["content_excerpt"])]
    assert {item["id"] for item in result} == {1, 13, 14, 17}
    assert next(item for item in result if item["id"] == 14)["scope_note"]


@pytest.mark.parametrize(("output", "mode", "ids"), [
    ('{"source_codes":["S1"]}', "configured-model", [1]),
    ('```json\n{"source_codes":["S1"]}\n```', "configured-model", [1]),
    ('{"source_codes":["S1","S1"]}', "configured-model", [1]),
    ('{"source_codes":["NOT-A-SOURCE"]}', "evidence-template", [1, 2]),
    ('{"source_codes":["S1"],"claim":"期末占99%"}', "evidence-template", [1, 2]),
    ('期末占99% [S1]', "evidence-template", [1, 2]),
    ('{"source_codes":[]}', "insufficient", []),
])
def test_model_selection_cannot_supply_answer_text(monkeypatch, output, mode, ids):
    monkeypatch.setattr(ai, "settings", replace(ai.settings, ai_base_url="test", ai_api_key="test", ai_model="test"))

    async def chat(messages, **kwargs):
        payload = json.loads(messages[-1]["content"].split("资料（JSON）：", 1)[1])
        assert [item["source_code"] for item in payload] == ["S1", "S2"]
        return output

    monkeypatch.setattr(ai, "_chat", chat)
    items = [
        {"id": 1, "source_code": "S1", "content_excerpt": "资料没有说明期末占比。"},
        {"id": 2, "source_code": "S2", "content_excerpt": "个人建议提前一周复习。"},
    ]
    answer, actual_mode, actual_ids = asyncio.run(ai.answer_from_evidence("如何准备期末？", items))
    assert (actual_mode, actual_ids) == (mode, ids)
    assert "99%" not in answer
    assert ("资料没有说明期末占比。 [S1]" in answer) == bool(ids)


def test_review_tabs_and_withdrawal_stop_public_use(client, tokens):
    contributor = tokens("contributor_demo")
    reviewer = tokens("reviewer_demo")
    course = next(c for c in client.get("/api/courses").json() if c["name"] == "离散数学")
    payload = {"course_id": course["id"], "term": "2026冬", "raw_text": "复习离散数学时我用归纳魔方整理证明步骤和常见错误。"}
    draft = client.post("/api/experiences", json=payload, headers=contributor)
    assert draft.status_code == 200, draft.text
    exp = draft.json()["experience"]["id"]
    assert client.post(f"/api/experiences/{exp}/confirm", json={"confirm": True, "publication_authorized": True}, headers=contributor).status_code == 200
    queue = "/api/review/queue?queue_status=published"
    assert client.get(queue, headers=contributor).status_code == 403
    approved = client.post(f"/api/experiences/{exp}/review", json={"action": "approve", "claim_group": "归纳魔方复习"}, headers=reviewer)
    assert approved.status_code == 200, approved.text
    sid = approved.json()["experience"]["source_id"]
    assert sid is not None
    assert any(row["id"] == exp for row in client.get(queue, headers=reviewer).json()["results"])
    qa = {"course_id": course["id"], "term": "2026冬", "question": "归纳魔方复习该怎么做？"}
    before = client.post("/api/qa", headers=contributor, json=qa).json()
    assert sid in [c["id"] for c in before["citations"]]
    assert client.post(f"/api/experiences/{exp}/review", json={"action": "unpublish"}, headers=reviewer).status_code == 422
    withdraw = {"action": "unpublish", "reason": "示例资料需要更新"}
    assert client.post(f"/api/experiences/{exp}/review", json=withdraw, headers=contributor).status_code == 403
    assert client.post(f"/api/experiences/{exp}/review", json=withdraw, headers=reviewer).status_code == 200
    assert client.post(f"/api/experiences/{exp}/review", json=withdraw, headers=reviewer).status_code == 409
    assert not any(row["id"] == exp for row in client.get(queue, headers=reviewer).json()["results"])
    mine = next(row for row in client.get("/api/experiences/mine", headers=contributor).json()["results"] if row["id"] == exp)
    assert (mine["status"], mine["review_reason"]) == ("withdrawn", withdraw["reason"])
    assert sid not in [r["id"] for r in client.get("/api/search", params={"q": "归纳魔方"}).json()["results"]]
    assert sid not in [r["source_id"] for r in client.get("/api/credibility").json()["results"]]
    assert sid not in [c["id"] for c in client.post("/api/qa", json=qa).json()["citations"]]
    history = client.get(f"/api/answers/{before['answer_id']}", headers=contributor).json()
    assert history["evidence_unavailable"] and history["citations"] == [] and "归纳魔方整理证明" not in history["answer"]



def test_published_revision_requires_review_and_preserves_original(client, tokens):
    owner = tokens("contributor_demo")
    reviewer = tokens("reviewer_demo")
    course = next(c for c in client.get("/api/courses").json() if c["name"] == "离散数学")
    original = "【合成】复习证明时用紫色纸条标记推导步骤。"
    revised = "【合成】复习证明时改用单独的白色卡片。"
    created = client.post("/api/experiences", json={
        "course_id": course["id"], "term": "2026春", "raw_text": original
    }, headers=owner)
    assert created.status_code == 200, created.text
    url = f"/api/experiences/{created.json()['experience']['id']}"
    decision = {"action": "approve", "claim_group": "证明复习用纸条"}
    assert client.post(f"{url}/confirm", json={"confirm": True, "publication_authorized": True}, headers=owner).status_code == 200
    published = client.post(f"{url}/review", json=decision, headers=reviewer)
    assert published.status_code == 200, published.text
    source_id = published.json()["experience"]["source_id"]
    detail = f"/api/sources/{source_id}"
    assert client.get(detail).json()["raw_text"] == original

    assert client.patch(url, json={"raw_text": revised}, headers=owner).status_code == 409
    revision = client.post(f"{url}/revise", headers=owner)
    assert revision.status_code == 200, revision.text
    assert (revision.json()["status"], revision.json()["confirmed"]) == ("draft", False)
    assert client.get(detail).status_code == 404
    assert client.post(f"{url}/revise", headers=owner).status_code == 409
    assert client.patch(url, json={"raw_text": revised}, headers=owner).status_code == 200
    assert client.post(f"{url}/confirm", json={"confirm": True, "publication_authorized": True}, headers=owner).status_code == 200

    queue = client.get("/api/review/queue", headers=reviewer).json()["results"]
    record = next(item for item in queue if item["source_id"] == source_id)
    assert (record["original_raw_text"], record["raw_text"]) == (original, revised)
    assert client.get(detail).status_code == 404
    assert client.post(f"{url}/review", json=decision, headers=reviewer).status_code == 200
    assert client.get(detail).json()["raw_text"] == revised


def test_public_views_honor_current_summary_and_link_permissions(client, tokens):
    owner, reviewer, admin = (tokens(name) for name in ("contributor_demo", "reviewer_demo", "admin_demo"))
    course = next(c for c in client.get("/api/courses").json() if c["name"] == "离散数学")
    raw = "【合成】用赤铁矿色复习笔记按章节整理证明。"
    experience = client.post("/api/experiences", json={
        "course_id": course["id"], "term": "2026秋", "raw_text": raw
    }, headers=owner).json()["experience"]
    url = f"/api/experiences/{experience['id']}"
    assert client.post(f"{url}/confirm", json={"confirm": True, "publication_authorized": True}, headers=owner).status_code == 200
    decision = client.post(f"{url}/review", json={"action": "approve", "claim_group": "笔记整理"}, headers=reviewer)
    detail = f"/api/sources/{decision.json()['experience']['source_id']}"
    assert client.get(detail).json()["raw_text"] == raw
    before = client.get("/api/dashboard").json()["active_sources"]
    answer = client.post("/api/qa", headers=owner, json={
        "question": "赤铁矿色复习笔记怎么使用？", "course_id": course["id"], "term": "2026秋"
    }).json()
    source_id = int(detail.rsplit("/", 1)[1])
    assert any(item["id"] == source_id for item in answer["citations"])

    summary = {"permission": "abstract_allowed", "reason": "仅保留获准摘要",
               "content_excerpt": "用分色归纳法整理证明步骤。", "confirm_reviewed": True}
    assert client.put(detail + "/permission", json=summary, headers=admin).status_code == 200
    public_detail = client.get(detail).json()
    assert "raw_text" not in public_detail and "structured" not in public_detail
    assert public_detail["content_excerpt"] == summary["content_excerpt"]
    results = client.get("/api/search", params={"q": "赤铁矿色"}).json()["results"]
    assert all(item["id"] != source_id for item in results)
    history = client.get(f"/api/answers/{answer['answer_id']}", headers=owner).json()
    assert history["evidence_unavailable"] and history["citations"] == [] and raw not in history["answer"]

    assert client.put(detail + "/permission", json={
        "permission": "link_only", "reason": "仅保留来源定位"
    }, headers=admin).status_code == 200
    assert client.get("/api/dashboard").json()["active_sources"] == before - 1
    assert "content_excerpt" not in client.get(detail).json()


def test_credibility_groups_by_term_and_retains_complete_ties(client, tokens):
    admin = tokens("admin_demo")
    course = next(c for c in client.get("/api/courses").json() if c["name"] == "离散数学")
    source_ids = []
    for suffix, term in (("a", "2026春"), ("b", "2026春"), ("c", "2026秋")):
        response = client.post("/api/sources", headers=admin, json={
            "title": f"合成复习记录 {suffix}", "url": f"https://example.org/term-check-{suffix}",
            "course_id": course["id"], "term": term, "claim_group": "彩色标记复习样例",
            "published_at": "2026-11-01", "content_excerpt": f"合成独立记录 {suffix}：使用分色记录梳理归纳证明。",
            "claim_review": {"scope": "term_specific", "origin": "independent", "basis": f"核查独立材料 {suffix}。"},
            **SYNTHETIC_PROOF, "permission_basis": "合成验收资料的已核查许可。",
            "permission": "abstract_allowed", "confirm_reviewed": True, "author_verified": True,
            "has_concrete_scenario": True, "has_actionable_detail": True,
        })
        assert response.status_code == 200, response.text
        source_ids.append(response.json()["source"]["id"])
        verified = client.put(f"/api/sources/{source_ids[-1]}/link-status", headers=admin, json={
            "link_status": "verified", "reason": "已核验合成验收链接",
        })
        assert verified.status_code == 200, verified.text
    rows = {item["source_id"]: item for item in client.get("/api/credibility").json()["results"]}
    spring_a, spring_b, fall = (rows[source_id] for source_id in source_ids)
    assert spring_a["score_a"] == spring_b["score_a"] == 80
    assert spring_a["tied_for_first"] and spring_b["tied_for_first"]
    assert fall["score_a"] == 50 and not fall["most_credible"]



def test_bigmodel_standard_api_request_without_live_credentials(client, monkeypatch):
    configured = replace(ai.settings, ai_base_url="https://open.bigmodel.cn/api/paas/v4",
                         ai_api_key="synthetic-test-token", ai_model="glm-4.7-flash")
    monkeypatch.setattr(ai, "settings", configured)
    monkeypatch.setattr(llm, "settings", configured)
    client_factory = httpx.AsyncClient

    def mock_bigmodel(request):
        assert str(request.url) == "https://open.bigmodel.cn/api/paas/v4/chat/completions"
        assert request.headers["Authorization"] == "Bearer synthetic-test-token"
        payload = json.loads(request.content)
        assert payload["model"] == "glm-4.7-flash"
        assert payload["thinking"] == {"type": "disabled"}
        assert payload["do_sample"] is False
        assert "response_format" not in payload
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"source_codes":["DEMO"]}'}}]})

    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda **kwargs: client_factory(
        **kwargs, transport=httpx.MockTransport(mock_bigmodel)
    ))
    answer, mode, ids = asyncio.run(ai.answer_from_evidence("怎么准备证明题？", [
        {"id": 1, "source_code": "DEMO", "content_excerpt": "先写出每步的理由。"}
    ]))
    assert (mode, ids) == ("configured-model", [1])
    assert "先写出每步的理由。 [DEMO]" in answer



def test_feedback_requires_resolution_before_closing(client, tokens):
    reader, reviewer = (tokens(name) for name in ("reader_demo", "reviewer_demo"))
    source = next(item for item in client.get("/api/search").json()["results"] if not item["navigation_only"])
    created = client.post("/api/feedback", json={
        "target_type": "source", "target_id": source["id"], "category": "outdated",
        "description": "合成复核案例，请核对资料仍然适用。"
    }, headers=reader)
    assert created.status_code == 200, created.text
    url = f"/api/feedback/{created.json()['feedback_id']}"
    for status, note, expected in [
        ("maintained", "  ", 422),
        ("withdrawn", "拟下架资料", 409),
        ("needs_more_evidence", "请提供新学期来源", 200),
        ("maintained", "核对后仍适用于所标注学期", 200),
        ("disputed", "已结案尝试变更", 409),
    ]:
        response = client.patch(url, json={"status": status, "handling_note": note}, headers=reviewer)
        assert response.status_code == expected, response.text



@pytest.mark.parametrize("override", [
    {"title": "   "},
    {"claim_group": "  "},
    {"url": "https://"},
    {"url": "https://account:secret@example.org/course"},
    {"url": "https://exa mple.org/course"},
    {"published_at": "2026-02-30"},
    {"school": "不属于所选课程的学校"},
])
def test_source_registration_rejects_invalid_metadata(client, tokens, override):
    admin = tokens("admin_demo")
    course = next(item for item in client.get("/api/courses").json() if item["name"] == "离散数学")
    payload = {
        "title": "合成来源登记样例", "url": "https://example.org/source-validation",
        "course_id": course["id"], "claim_group": "来源登记校验", "permission": "link_only",
    }
    response = client.post("/api/sources", json=payload | override, headers=admin)
    assert response.status_code == 422, response.text


def test_reposts_are_normalized_and_cannot_cross_semesters(client, tokens):
    admin = tokens("admin_demo")
    course = next(item for item in client.get("/api/courses").json() if item["name"] == "离散数学")
    payload = {
        "title": "来源归并测试", "url": "https://example.org/original",
        "course_id": course["id"], "term": "2026春", "claim_group": "证明复习归并",
        "permission": "link_only",
    }
    original = client.post("/api/sources", json=payload, headers=admin)
    assert original.status_code == 200, original.text
    original_id = original.json()["source"]["id"]
    first_copy = client.post("/api/sources", json=payload | {
        "url": "https://example.org/copy-a", "duplicate_of_id": original_id
    }, headers=admin)
    assert first_copy.status_code == 200, first_copy.text
    copy_id = first_copy.json()["source"]["id"]
    second_copy = client.post("/api/sources", json=payload | {
        "url": "https://example.org/copy-b", "duplicate_of_id": copy_id
    }, headers=admin)
    assert second_copy.status_code == 200, second_copy.text
    assert second_copy.json()["source"]["duplicate_of_id"] == original_id
    rejected = client.post("/api/sources", json=payload | {
        "url": "https://example.org/copy-c", "term": "2026秋", "duplicate_of_id": copy_id
    }, headers=admin)
    assert rejected.status_code == 422


def test_public_semesters_follow_source_eligibility(client, tokens):
    admin = tokens("admin_demo")
    course = next(item for item in client.get("/api/courses").json() if item["name"] == "离散数学")
    term = "2027冬"
    added = client.post("/api/sources", headers=admin, json={
        "title": "合成学期筛选数据", "url": "https://example.org/new-public-term",
        "course_id": course["id"], "term": term, "claim_group": "学期筛选测试",
        "permission": "link_only",
    })
    assert added.status_code == 200, added.text
    source_id = added.json()["source"]["id"]
    terms = client.get("/api/search/terms").json()
    assert term in terms["terms"] and term in terms["by_course"][str(course["id"])]
    assert client.put(f"/api/sources/{source_id}/link-status", headers=admin, json={
        "link_status": "invalid", "reason": "测试链接已核验失效"
    }).status_code == 200
    assert term not in client.get("/api/search/terms").json()["terms"]


def test_qa_does_not_use_course_metadata_as_evidence(client, monkeypatch):
    async def no_lexical_match_must_not_call_chat(*args, **kwargs):
        pytest.fail("An unrelated question reached the model")

    monkeypatch.setattr(ai, "_chat", no_lexical_match_must_not_call_chat)
    course = next(item for item in client.get("/api/courses").json() if item["name"] == "线性代数")
    response = client.post("/api/qa", json={
        "course_id": course["id"], "term": "2026春",
        "question": "线性代数2026春的火星着陆器燃料系统参数是多少？",
    })
    assert response.status_code == 200, response.text
    assert response.json()["model_mode"] == "insufficient"
    assert response.json()["citations"] == []


def test_qa_infers_term_and_requests_clarification_for_same_name_courses(client):
    from app.database import SessionLocal
    from app.models import Course

    answer = client.post("/api/qa", json={"question": "线性代数2026年春季可以怎样练习矩阵变换？"})
    assert answer.status_code == 200, answer.text
    assert any(citation["source_code"] == "M1" for citation in answer.json()["citations"])
    assert all(citation["term"] in ("2026春", "") for citation in answer.json()["citations"])

    with SessionLocal() as session:
        other = Course(school="合成演示外校", name="线性代数", code="TEST-DUP-COURSE", default_term="2026春", active=True)
        session.add(other)
        session.commit()
        other_id = other.id
    try:
        ambiguous = client.post("/api/qa", json={"question": "线性代数可以怎样练习矩阵变换？"})
        assert ambiguous.status_code == 422
        assert "请先选择课程及学校" in ambiguous.json()["detail"]
    finally:
        with SessionLocal() as session:
            session.delete(session.get(Course, other_id))
            session.commit()



def test_official_questions_require_current_official_evidence(client, tokens):
    course = next(row for row in client.get("/api/courses").json() if row["name"] == "线性代数")
    admin = tokens("admin_demo")
    request = {"course_id": course["id"], "term": "2026春", "question": "线性代数期末考试占总评多少百分比？"}
    empty = client.post("/api/qa", json=request).json()
    assert empty["model_mode"] == "insufficient" and not empty["citations"]
    assert "官方资料" in empty["answer"]

    source = client.post("/api/sources", headers=admin, json={
        "title": "线性代数官方考核办法（合成测试资料）",
        "course_id": course["id"], "term": "2026春", "url": "https://example.org/synthetic-assessment",
        "claim_group": "合成教学公告", "source_type": "official_document",
        "official": True, "current_official_fact": True, "permission": "abstract_allowed",
        **SYNTHETIC_PROOF, "permission_basis": "合成验收资料的已核查许可。",
        "confirm_reviewed": True, "content_excerpt": "合成案例中，线性代数期末考试占总评百分比为百分之六十。",
    })
    assert source.status_code == 200, source.text
    registered = source.json()["source"]
    code = registered["source_code"]
    unchecked = client.post("/api/qa", json=request).json()
    assert not unchecked["citations"]
    verified = client.put(f"/api/sources/{registered['id']}/link-status", headers=admin, json={
        "link_status": "verified", "reason": "合成验收：模拟管理员核验。",
    })
    assert verified.status_code == 200
    matched = client.post("/api/qa", json=request).json()
    assert [item["source_code"] for item in matched["citations"]] == [code]
    other_term = client.post("/api/qa", json=request | {"term": "2027春"}).json()
    assert other_term["model_mode"] == "insufficient" and not other_term["citations"]


def test_ai_requires_verified_links_and_rechecks_saved_answers(client, tokens):
    from sqlalchemy import select

    from app.database import SessionLocal
    from app.models import AnswerRecord, EvidenceLink, User

    owner, admin, reviewer = (tokens(account) for account in ("reader_demo", "admin_demo", "reviewer_demo"))
    course = next(row for row in client.get("/api/courses").json() if row["name"] == "离散数学")
    term = "2030秋"
    question = "石榴铅笔法该如何复习？"
    created = client.post("/api/sources", headers=admin, json={
        "title": "石榴铅笔法练习（合成验收）", "course_id": course["id"], "term": term,
        "url": "https://example.invalid/check-pencil-source", "claim_group": "合成验收石榴铅笔",
        "source_type": "external_answer", "permission": "abstract_allowed",
        "confirm_reviewed": True, **SYNTHETIC_PROOF, "permission_basis": "仅供自动化验收的合成资料。",
        "content_excerpt": "石榴铅笔法使用两种颜色区分证明步骤和结论。",
    })
    assert created.status_code == 200, created.text
    source_id = created.json()["source"]["id"]
    source_path = f"/api/sources/{source_id}"
    question_scope = {"course_id": course["id"], "term": term, "question": question}
    search_scope = {"course_id": course["id"], "term": term, "q": "石榴铅笔法"}

    def ask():
        result = client.post("/api/qa", headers=owner, json=question_scope)
        assert result.status_code == 200, result.text
        return result.json()

    def set_status(value, **extra):
        result = client.put(f"{source_path}/link-status", headers=admin, json={
            "link_status": value, "reason": "合成验收：模拟人工检查结果。", **extra,
        })
        assert result.status_code == 200, result.text
        assert result.json()["source"]["link_status"] == value
        return result.json()["source"]

    assert client.get(source_path).json()["link_status"] == "unchecked"
    assert any(row["id"] == source_id for row in client.get("/api/search", params=search_scope).json()["results"])
    assert not ask()["citations"]
    assert client.put(f"{source_path}/link-status", headers=reviewer,
                      json={"link_status": "verified", "reason": "仅管理员可以核验"}).status_code == 403

    with SessionLocal() as db:
        user_id = db.scalar(select(User.id).where(User.username == "reader_demo"))
        old = AnswerRecord(user_id=user_id, question=question, answer_text="旧版引用快照",
                           course_id=course["id"], term=term)
        db.add(old)
        db.flush()
        old_id = old.id
        db.add(EvidenceLink(answer_id=old_id, source_id=source_id, claim="旧版引用快照"))
        db.commit()
    old_history = client.get(f"/api/answers/{old_id}", headers=owner).json()
    assert old_history["evidence_unavailable"] and not old_history["citations"]
    assert "旧版引用快照" not in old_history["answer"]

    set_status("verified")
    initial = ask()
    assert [row["id"] for row in initial["citations"]] == [source_id]
    history_path = f"/api/answers/{initial['answer_id']}"
    assert client.get(history_path, headers=owner).json()["evidence_unavailable"] is False
    set_status("unchecked")
    assert client.get(source_path).status_code == 200
    assert not ask()["citations"]
    history = client.get(history_path, headers=owner).json()
    assert history["evidence_unavailable"] and not history["citations"]
    invalid = set_status("invalid")
    assert client.get(source_path).status_code == 404
    assert not ask()["citations"]
    set_status("verified", restoration={"confirm_reviewed": True, "basis_action": "reuse",
                                       "expected_updated_at": invalid["updated_at"], "course_name": invalid["course_name"]})
    assert [row["id"] for row in ask()["citations"]] == [source_id]
    assert client.get(history_path, headers=owner).json()["evidence_unavailable"]


@pytest.mark.parametrize("question", [
    "请总结私人群聊里某个同学的对话。",
    "某位同学当时在私人群里说了什么？",
    "我想知道这门课所有学生的成绩排名。",
    "不存在的量子拓扑管理学这门课有哪些复习资料？",
])
def test_private_and_unscoped_course_questions_skip_retrieval(client, monkeypatch, question):
    from app import main

    async def unexpected_call(*args, **kwargs):
        pytest.fail("The question should be resolved before retrieving any sources")

    monkeypatch.setattr(main, "retrieve_evidence", unexpected_call)
    checked = client.post("/api/qa", json={"question": question})
    assert checked.status_code == 200, checked.text
    assert checked.json()["sufficiency"] == "insufficient"
    assert not checked.json()["citations"]



@pytest.mark.parametrize("legacy_projection", [False, True])
def test_source_feedback_requires_a_matching_correction_record(client, tokens, legacy_projection):
    admin, reviewer, reader = (tokens(role) for role in ("admin_demo", "reviewer_demo", "reader_demo"))
    def create_source(name):
        response = client.post("/api/sources", headers=admin, json={
            "title": f"反馈验收 {name}", "url": f"https://example.org/feedback-{name}",
            **SYNTHETIC_PROOF, "permission_basis": "合成验收资料的已核查许可。",
            "claim_group": "反馈验收", "permission": "abstract_allowed", "confirm_reviewed": True,
            "content_excerpt": "更新前的获准摘要。",
        })
        assert response.status_code == 200, response.text
        return response.json()["source"]["id"]

    target_id, other_id = create_source("target"), create_source("other")

    def update_excerpt(source_id, excerpt):
        response = client.put(f"/api/sources/{source_id}/permission", headers=admin, json={
            "permission": "abstract_allowed", "reason": "重新核对并保存获准摘要",
            **SYNTHETIC_PROOF, "permission_basis": "合成验收资料的已核查许可。",
            "content_excerpt": excerpt, "confirm_reviewed": True,
        })
        assert response.status_code == 200, response.text

    update_excerpt(target_id, "提交反馈前更新的摘要。")
    submitted = client.post("/api/feedback", headers=reader, json={
        "target_type": "source", "target_id": target_id, "category": "incorrect",
        "description": "请核对这条资料的授权摘要是否准确。",
    })
    assert submitted.status_code == 200, submitted.text
    id_ = submitted.json()["feedback_id"]
    url = f"/api/feedback/{id_}"
    options = url + "/resolutions?status=updated"
    assert client.get(options, headers=reader).status_code == 403
    assert client.get(options, headers=reviewer).json()["results"] == []

    update_excerpt(target_id, "提交反馈前更新的摘要。")
    update_excerpt(other_id, "另外一个来源的摘要。")
    assert client.get(options, headers=reviewer).json()["results"] == []
    audits = client.get("/api/admin/logs", headers=admin).json()["operation_logs"]
    unrelated = next(item for item in audits if item["target_id"] == str(other_id)
                     and item["action"] == "source.permission.update")
    decision = {"status": "updated", "handling_note": "核对并修订了实际摘要。"}
    wrong = client.patch(url, headers=reviewer, json=decision | {"resolution_log_id": unrelated["id"]})
    assert wrong.status_code == 409
    update_excerpt(target_id, "提交反馈后实际修订的获准摘要。")
    if legacy_projection:
        with SessionLocal.begin() as db:
            operation = db.scalar(select(OperationLog).where(
                OperationLog.action == "source.permission.update",
                OperationLog.target_id == str(target_id),
            ).order_by(OperationLog.id.desc()).limit(1))
            assert operation.details["old_permission"] == operation.details["new_permission"] == "abstract_allowed"
            operation.details = {key: value for key, value in operation.details.items()
                                 if key not in {"old_permission", "new_permission"}}
    record, = client.get(options, headers=reviewer).json()["results"]
    assert record["action"] == "source.permission.update"
    assert "details" not in record
    handled = client.patch(url, headers=reviewer, json=decision | {"resolution_log_id": record["id"]})
    assert handled.status_code == 200, handled.text
    assert handled.json()["handled_at"] and handled.json()["resolution_log_id"] == record["id"]
    own = next(row for row in client.get("/api/feedback", headers=reader).json()["results"] if row["id"] == id_)
    assert own["status"] == "updated" and own["handled_at"]
    assert "resolution_log_id" not in own


def test_feedback_can_link_a_verified_source_withdrawal(client, tokens):
    admin, reviewer, reader = (tokens(role) for role in ("admin_demo", "reviewer_demo", "reader_demo"))
    registered = client.post("/api/sources", headers=admin, json={
        "title": "失效反馈验收来源", "url": "https://example.org/feedback-withdrawal",
        "claim_group": "核查过期链接", "permission": "link_only",
    })
    assert registered.status_code == 200, registered.text
    source_url = f"/api/sources/{registered.json()['source']['id']}"
    submitted = client.post("/api/feedback", headers=reader, json={
        "target_type": "source", "target_id": registered.json()["source"]["id"],
        "category": "outdated", "description": "此链接已经失效，请人工核验并处理。",
    })
    assert submitted.status_code == 200, submitted.text
    case_url = f"/api/feedback/{submitted.json()['feedback_id']}"
    options = case_url + "/resolutions?status=withdrawn"
    assert client.get(options, headers=reviewer).json()["results"] == []
    changed = client.put(source_url + "/link-status", headers=admin, json={
        "link_status": "invalid", "reason": "人工已核验，该来源链接失效。",
    })
    assert changed.status_code == 200, changed.text
    assert client.get(source_url).status_code == 404
    entry, = client.get(options, headers=reviewer).json()["results"]
    closed = client.patch(case_url, headers=reviewer, json={
        "status": "withdrawn", "handling_note": "管理员确认链接失效，已退出公开目录。",
        "resolution_log_id": entry["id"],
    })
    assert closed.status_code == 200, closed.text
    assert closed.json()["resolution_log_id"] == entry["id"]


def test_feedback_resolution_migrates_existing_rows(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, text
    from app import database

    legacy = create_engine(f"sqlite:///{(tmp_path / 'legacy.db').as_posix()}")
    monkeypatch.setattr(database, "engine", legacy)
    try:
        with legacy.begin() as connection:
            connection.execute(text("CREATE TABLE operation_logs (id INTEGER PRIMARY KEY)"))
            connection.execute(text("CREATE TABLE feedback (id INTEGER PRIMARY KEY, status VARCHAR(40))"))
            connection.execute(text("INSERT INTO feedback (id, status) VALUES (1, 'maintained')"))
        database.ensure_schema_compatibility()
        database.ensure_schema_compatibility()
        with legacy.connect() as connection:
            row = connection.execute(text("SELECT status, resolution_log_id FROM feedback WHERE id=1")).one()
            assert tuple(row) == ("maintained", None)
    finally:
        legacy.dispose()



def test_experience_feedback_uses_the_reviewers_withdrawal_record(client, tokens):
    owner, reviewer, reader = (tokens(role) for role in ("contributor_demo", "reviewer_demo", "reader_demo"))
    course = next(item for item in client.get("/api/courses").json() if item["name"] == "离散数学")
    drafted = client.post("/api/experiences", headers=owner, json={
        "course_id": course["id"], "term": "2026春", "raw_text": "【合成】复习时按证明方法整理笔记。",
    })
    assert drafted.status_code == 200, drafted.text
    experience_id = drafted.json()["experience"]["id"]
    experience_url = f"/api/experiences/{experience_id}"
    assert client.post(experience_url + "/confirm", headers=owner, json={"confirm": True, "publication_authorized": True}).status_code == 200
    published = client.post(experience_url + "/review", headers=reviewer,
                            json={"action": "approve", "claim_group": "证明复习经验"})
    assert published.status_code == 200, published.text
    submitted = client.post("/api/feedback", headers=reader, json={
        "target_type": "experience", "target_id": experience_id, "category": "outdated",
        "description": "这条复习经验已经过时，需要安排下架。",
    })
    assert submitted.status_code == 200, submitted.text
    case = f"/api/feedback/{submitted.json()['feedback_id']}"
    assert client.get(case + "/resolutions?status=withdrawn", headers=reviewer).json()["results"] == []
    removed = client.post(experience_url + "/review", headers=reviewer,
                          json={"action": "unpublish", "reason": "确认旧经验需要撤下。"})
    assert removed.status_code == 200, removed.text
    audit, = client.get(case + "/resolutions?status=withdrawn", headers=reviewer).json()["results"]
    assert audit["action"] == "experience.unpublish"
    closed = client.patch(case, headers=reviewer, json={
        "status": "withdrawn", "handling_note": "确认旧经验已下架。", "resolution_log_id": audit["id"],
    })
    assert closed.status_code == 200, closed.text



def test_admin_audit_filters_keep_review_and_operation_scopes_distinct(client, tokens):
    from sqlalchemy import select
    from app.database import SessionLocal
    from app.models import Experience, OperationLog, ReviewLog, User, utcnow

    admin = tokens("admin_demo")
    reviewer = tokens("reviewer_demo")
    with SessionLocal() as db:
        experience_id = db.scalar(select(Experience.id).limit(1))
        user_id = db.scalar(select(User.id).where(User.username == "admin_demo"))
        now = utcnow()
        older = OperationLog(actor_id=user_id, action="experience.audit-first", target_type="experience",
                             target_id=str(experience_id), created_at=now)
        newer = OperationLog(actor_id=user_id, action="experience.audit-second", target_type="experience",
                             target_id=str(experience_id), created_at=now)
        other = OperationLog(actor_id=user_id, action="source.audit-other", target_type="source",
                             target_id=str(experience_id), created_at=now)
        review = ReviewLog(reviewer_id=user_id, experience_id=experience_id, action="approve",
                           reason="合成审计筛选测试", created_at=now)
        db.add_all([older, newer, other, review])
        db.commit()
        newer_id, other_id, review_id = newer.id, other.id, review.id

    path = "/api/admin/logs"
    assert client.get(path, headers=reviewer, params={"operation_id": newer_id}).status_code == 403
    scope = client.get(path, headers=admin, params={
        "target_type": "experience", "target_id": str(experience_id), "limit": 1,
    }).json()
    assert [entry["id"] for entry in scope["operation_logs"]] == [newer_id]
    assert [entry["id"] for entry in scope["review_logs"]] == [review_id]
    assert scope["has_more"]["operation_logs"] is True

    source = client.get(path, headers=admin, params={"target_type": "source", "operation_id": other_id}).json()
    assert [entry["id"] for entry in source["operation_logs"]] == [other_id]
    assert source["review_logs"] == [] and source["has_more"]["operation_logs"] is False

    mismatch = client.get(path, headers=admin, params={"target_type": "feedback", "operation_id": other_id}).json()
    assert not mismatch["operation_logs"] and not mismatch["review_logs"]
    assert client.get(path, headers=admin, params={"limit": 501}).status_code == 422
