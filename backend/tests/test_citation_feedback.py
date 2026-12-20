from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import event, select

from app.database import SessionLocal
from app.models import EvidenceLink, Feedback, FeedbackCitationContext, SourceRecord
from app.services.feedback import LEGACY_CONTEXT_MARKER, citation_snapshot


@pytest.fixture
def roles(tokens):
    return {role: tokens(role + "_demo") for role in ("reader", "contributor", "reviewer", "admin")}


def answer(client, headers=None, term=None):
    course = next(row for row in client.get("/api/courses").json() if row["name"] == "线性代数")
    response = client.post("/api/qa", headers=headers,
                           json={"question": "线性代数期末应该怎么准备？", "course_id": course["id"], "term": term})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["citations"]
    return result


def report_body(result, index=0, **changes):
    citation = result["citations"][index]
    return {
        "target_type": "source", "target_id": citation["id"], "category": "irrelevant_citation",
        "description": "请复核这条引用的适用范围 " + uuid4().hex,
        "citation": {"answer_id": result["answer_id"], "evidence_link_id": citation["evidence_link_id"]},
    } | changes


def view(client, headers, feedback_id):
    result = client.get("/api/feedback", headers=headers)
    assert result.headers["cache-control"] == "private, no-store"
    return next((row for row in result.json()["results"] if row["id"] == feedback_id), None)


def test_exact_saved_citations_keep_separate_context_and_owner_access(client, roles):
    result = answer(client, roles["reader"])
    assert len(result["citations"]) >= 2
    ids = []
    for index in (0, 1):
        payload = report_body(result, index)
        response = client.post("/api/feedback", headers=roles["reader"], json=payload)
        assert response.status_code == 200, response.text
        feedback_id = response.json()["feedback_id"]
        ids.append(feedback_id)
        owned = view(client, roles["reader"], feedback_id)
        assert owned["description"] == payload["description"]
        assert owned["target_id"] == result["citations"][index]["id"]
        context = owned["citation_context"]
        assert context["state"] == "current" and context["citation_no"] == index + 1
        assert context["answer_id"] == result["answer_id"]
        assert context["evidence_link_id"] == result["citations"][index]["evidence_link_id"]
        assert context["source_course_id"] and context["source_version"]
        assert context["source_term"] and context["requested_term"] is None
        assert result["question"] not in str(owned)
        assert view(client, roles["contributor"], feedback_id) is None
        staff = view(client, roles["reviewer"], feedback_id)
        assert staff["citation_context"] == {key: value for key, value in context.items()
                                             if key not in {"answer_id", "evidence_link_id"}}
        assert client.get(f"/api/feedback/{feedback_id}/source", headers=roles["reviewer"]).status_code == 200
        with SessionLocal() as db:
            stored = db.get(FeedbackCitationContext, feedback_id)
            link = db.get(EvidenceLink, stored.evidence_link_id)
            span = stored.snapshot.get("source_excerpt_span")
            if span:
                assert link.source.content_excerpt[span["start"]:span["end"]] == link.claim
            assert "claim_id" not in stored.snapshot and "question" not in stored.snapshot
    assert len(set(ids)) == 2
    history = client.get(f"/api/answers/{result['answer_id']}", headers=roles["reader"]).json()
    assert [row["evidence_link_id"] for row in history["citations"]] == [
        row["evidence_link_id"] for row in result["citations"]]


def test_term_snapshot_and_legacy_evidence_link_with_unknown_version(client, roles):
    result = answer(client, roles["reader"], term="2024秋")
    new = report_body(result)
    feedback_id = client.post("/api/feedback", headers=roles["reader"], json=new).json()["feedback_id"]
    context = view(client, roles["reader"], feedback_id)["citation_context"]
    assert context["requested_term"] == "2024秋"
    assert context["source_term"] == result["citations"][0]["term"]
    with SessionLocal.begin() as db:
        db.get(EvidenceLink, new["citation"]["evidence_link_id"]).citation_snapshot = None
    legacy = client.post("/api/feedback", headers=roles["reader"], json=report_body(result))
    assert legacy.status_code == 200, legacy.text
    context = view(client, roles["reader"], legacy.json()["feedback_id"])["citation_context"]
    assert context["state"] == "current" and context["requested_term"] == "2024秋"
    assert context["source_version"] is None and context["source_term"] is None


def test_rejects_fabricated_mismatched_or_cross_account_references(client, roles):
    first = answer(client, roles["reader"])
    second = answer(client, roles["reader"])
    payload = report_body(first)
    for reference, status in [
        (payload["citation"] | {"answer_id": 2**63 - 1}, 404),
        (payload["citation"] | {"evidence_link_id": 2**63 - 1}, 404),
        (report_body(second)["citation"] | {"answer_id": first["answer_id"]}, 404),
        (payload["citation"] | {"claim_id": 1}, 422),
        (payload["citation"] | {"quote": "客户端指定引用内容"}, 422),
        (payload["citation"] | {"evidence_link_id": True}, 422),
    ]:
        assert client.post("/api/feedback", headers=roles["reader"], json=payload | {"citation": reference}).status_code == status
    wrong_source = first["citations"][1]["id"]
    assert client.post("/api/feedback", headers=roles["reader"], json=payload | {"target_id": wrong_source}).status_code == 404
    for account in ["reviewer", "admin", "contributor"]:
        assert client.post("/api/feedback", headers=roles[account], json=payload).status_code == 404
        assert client.get(f"/api/answers/{first['answer_id']}", headers=roles[account]).status_code == 404


@pytest.mark.parametrize("change", ["permission", "link", "revision"])
def test_unavailable_citation_allows_only_metadata_and_deletion_detaches(client, roles, change):
    result = answer(client, roles["reader"])
    body = report_body(result)
    with SessionLocal.begin() as db:
        source = db.get(SourceRecord, body["target_id"])
        prior = {field: getattr(source, field) for field in ("permission", "url", "link_status", "content_excerpt", "updated_at")}
        if change == "permission":
            source.permission = "prohibited"
        elif change == "link":
            source.url, source.link_status = "https://example.test/expired", "invalid"
        else:
            source.content_excerpt += "（来源内容随后修订）"
    try:
        response = client.post("/api/feedback", headers=roles["reader"], json=body)
        assert response.status_code == 200, response.text
        feedback_id = response.json()["feedback_id"]
        reviewed = view(client, roles["reviewer"], feedback_id)["citation_context"]
        assert reviewed["state"] == "unavailable" and "source_excerpt_span" not in reviewed
        assert "quote" not in reviewed and "credibility_score" not in reviewed
        assert client.get(f"/api/feedback/{feedback_id}/source", headers=roles["reviewer"]).status_code == 404
        history = client.get(f"/api/answers/{result['answer_id']}", headers=roles["reader"]).json()
        assert history["evidence_unavailable"] and not history["citations"]
        assert client.delete(f"/api/answers/{result['answer_id']}", headers=roles["reader"]).status_code == 204
        assert client.post("/api/feedback", headers=roles["reader"], json=body).status_code == 404
        assert view(client, roles["reader"], feedback_id)["citation_context"] == {"state": "detached"}
        assert client.get(f"/api/feedback/{feedback_id}/source", headers=roles["reviewer"]).status_code == 404
        with SessionLocal() as db:
            context = db.get(FeedbackCitationContext, feedback_id)
            assert context.answer_id is None and context.evidence_link_id is None and context.snapshot == {}
            assert db.get(Feedback, feedback_id).submission_digest is None
    finally:
        with SessionLocal.begin() as db:
            source = db.get(SourceRecord, body["target_id"])
            for field, value in prior.items():
                setattr(source, field, value)


def test_guest_has_generic_fallback_and_protected_legacy_content_stays_in_storage(client, roles):
    result = answer(client)
    citation = result["citations"][0]
    assert citation["evidence_link_id"] is None
    body = report_body(result)
    assert client.post("/api/feedback", headers=roles["reader"], json=body | {
        "citation": body["citation"] | {"evidence_link_id": 1}
    }).status_code == 404
    body.pop("citation")
    body["request_id"] = str(uuid4())
    assert client.post("/api/feedback", headers=roles["reader"], json=body | {
        "description": "请打电话 13800138000 查看无法公开的内容"
    }).status_code == 422
    response = client.post("/api/feedback", headers=roles["reader"], json=body)
    assert response.status_code == 200, response.text
    feedback_id = response.json()["feedback_id"]
    assert client.post("/api/feedback", headers=roles["reader"], json=body).json()["feedback_id"] == feedback_id
    assert "citation_context" not in view(client, roles["reader"], feedback_id)
    other = client.post("/api/feedback", headers=roles["contributor"], json=body)
    assert other.status_code == 200 and other.json()["feedback_id"] != feedback_id
    assert view(client, roles["contributor"], feedback_id) is None
    original = body["description"] + LEGACY_CONTEXT_MARKER + "原始问题：旧资料中的私密问题和引用 ID"
    with SessionLocal.begin() as db:
        row = db.get(Feedback, feedback_id)
        row.description = original
        row.submission_digest = None
    visible = view(client, roles["reviewer"], feedback_id)
    assert visible["legacy_citation_context"] and visible["description"] == body["description"]
    assert "旧资料中的私密问题" not in str(visible) and "citation_context" not in visible
    with SessionLocal() as db:
        assert db.get(Feedback, feedback_id).description == original
        assert db.get(FeedbackCitationContext, feedback_id) is None


def test_identical_concurrent_retries_share_one_case_and_supplement_requeues(client, roles):
    body = report_body(answer(client, roles["reader"]))
    def send():
        return client.post("/api/feedback", headers=roles["reader"], json=body)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: send(), range(2)))
    assert [response.status_code for response in responses] == [200, 200]
    feedback_id = responses[0].json()["feedback_id"]
    assert responses[1].json()["feedback_id"] == feedback_id
    different = client.post("/api/feedback", headers=roles["reader"],
                            json=body | {"description": "其他补充情况需要独立核查"})
    assert different.json()["feedback_id"] != feedback_id
    endpoint = f"/api/feedback/{feedback_id}"
    held = client.patch(endpoint, headers=roles["reviewer"], json={
        "status": "needs_more_evidence", "handling_note": "请补充所指学期的大纲",
    }).json()
    assert held["status"] == "needs_more_evidence"
    supplied = client.post(endpoint + "/supplements", headers=roles["reader"], json={
        "requested_at": held["handled_at"], "description": "已补充可查验的校方大纲说明",
    })
    assert supplied.json() == {"id": feedback_id, "status": "pending"}
    history = client.get(endpoint + "/history", headers=roles["reader"]).json()["results"]
    assert [event["type"] for event in history] == ["review", "supplement"]
    assert view(client, roles["reader"], feedback_id)["citation_context"]["state"] == "current"
    assert client.patch(endpoint, headers=roles["reviewer"], json={
        "status": "updated", "handling_note": "没有实际更改记录",
    }).status_code == 409


def test_context_insert_failure_rolls_back_feedback(client, roles):
    body = report_body(answer(client, roles["reader"]))

    def fail(session):
        if any(isinstance(row, FeedbackCitationContext) for row in session.new):
            raise RuntimeError("synthetic citation context failure")

    event.listen(SessionLocal, "before_commit", fail)
    try:
        with pytest.raises(RuntimeError, match="synthetic citation context failure"):
            client.post("/api/feedback", headers=roles["reader"], json=body)
    finally:
        event.remove(SessionLocal, "before_commit", fail)
    with SessionLocal() as db:
        assert db.scalar(select(Feedback.id).where(Feedback.description == body["description"])) is None
    assert client.post("/api/feedback", headers=roles["reader"], json=body).status_code == 200


def test_only_a_unique_literal_quote_gets_source_offsets():
    source = SourceRecord(content_excerpt="前言。期末采用闭卷。补充说明。", term="2025秋")
    assert citation_snapshot(source, "期末采用闭卷。")["source_excerpt_span"] == {"start": 3, "end": 10}
    assert citation_snapshot(source, "期末采用开卷。")["source_excerpt_span"] is None
    source.content_excerpt += "期末采用闭卷。"
    assert citation_snapshot(source, "期末采用闭卷。")["source_excerpt_span"] is None
