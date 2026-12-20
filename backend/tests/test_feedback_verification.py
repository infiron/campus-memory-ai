import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import event, select

from app.database import SessionLocal
from app.models import AnswerRecord, Course, EvidenceLink, Experience, Feedback, FeedbackCitationContext
from app.models import FeedbackVerificationReport, LLMAttempt, SourceRecord, User
from app.services import feedback_verification as review, llm
from app.services.feedback import citation_snapshot


@pytest.fixture
def pilot(client, tokens, monkeypatch):
    monkeypatch.setattr(review, "settings", replace(review.settings, ai_feedback_review=True))
    identity = uuid4().hex
    monkeypatch.setattr(llm, "settings", replace(llm.settings, ai_base_url="http://127.0.0.1:18799/" + identity,
        ai_api_key="synthetic", ai_model=llm.GLM_MODEL, llm_requests_per_minute=600, llm_primary_group=identity))
    return client, {role: tokens(role + "_demo") for role in ("reader", "contributor", "reviewer", "admin")}


def fixture(pilot, quote="期末考试采用闭卷。", term="2026秋", evidence=None, *, same_origin=False, enrolled=True):
    client, roles = pilot
    key = uuid4().hex[:12]
    with SessionLocal.begin() as db:
        users = {role: db.scalar(select(User.id).where(User.username == role + "_demo")) for role in roles}
        course = Course(name="合成复核课程" + key, school="合成复核学校" + key)
        db.add(course)
        db.flush()

        def source(text, semester, creator, suffix, permission="full_text_allowed"):
            experience = Experience(course_id=course.id, term=semester, status="published", demo_data=True,
                                    submitter_id=users[creator], raw_text=text)
            db.add(experience)
            db.flush()
            row = SourceRecord(source_code=key + suffix, experience_id=experience.id, course_id=course.id,
                               school=course.school, term=semester, status="active", demo_data=True,
                               permission=permission, title="合成材料", content_excerpt=text)
            db.add(row)
            db.flush()
            return row

        anchor = source(quote, term, "admin", "A")
        witnesses = []
        for i, (text, semester, permission) in enumerate(evidence or []):
            witnesses.append(source(text, semester, "admin" if same_origin else "contributor", str(i), permission).id)
        answer = AnswerRecord(user_id=users["reader"], course_id=course.id, term=term,
                              question="PRIVATE QUESTION", answer_text="PRIVATE ANSWER")
        db.add(answer)
        db.flush()
        link = EvidenceLink(answer_id=answer.id, source_id=anchor.id, claim=quote,
                            citation_snapshot=citation_snapshot(anchor, quote))
        db.add(link)
        db.flush()
        payload = {"target_type": "source", "target_id": anchor.id, "category": "irrelevant_citation",
                   "description": "PRIVATE FEEDBACK " + key,
                   "citation": {"answer_id": answer.id, "evidence_link_id": link.id}}
    result = client.post("/api/feedback", headers=roles["reader"], json=payload)
    assert result.status_code == 200, result.text
    feedback_id = result.json()["feedback_id"]
    with SessionLocal.begin() as db:
        db.get(Feedback, feedback_id).demo_review = enrolled
    return feedback_id, payload["target_id"], payload["citation"]["answer_id"], witnesses


def run(pilot, case, role="reviewer"):
    client, roles = pilot
    return client.post(f"/api/feedback/{case}/verification", headers=roles[role])


def status(pilot, case, role="reviewer"):
    client, roles = pilot
    return client.get(f"/api/feedback/{case}/verification", headers=roles[role])


def mock(monkeypatch, behavior="contradicts", during=None):
    calls = []

    async def transport(profile, payload, timeout):
        wire = json.dumps(payload["messages"], ensure_ascii=False)
        assert "PRIVATE" not in wire and "禁止来源" not in wire
        calls.append(payload)
        if during:
            await during()
        if behavior == "timeout":
            raise TimeoutError
        if behavior == "overload":
            raise llm.Unavailable("verification_rate_limited", status=429, code="1305")
        passages = [p for item in json.loads(payload["messages"][-1]["content"])["claims"] for p in item["passages"]]
        result = {"judgments": [{"passage_id": ("invented" if behavior == "malformed" else row["passage_id"]),
                                "stance": behavior if behavior in {"supports", "irrelevant"} else "contradicts",
                                "quote": None if behavior == "irrelevant" else
                                    ("伪造引文" if behavior == "quotation" else row["text"])} for row in passages]}
        return {"model": profile.model, "choices": [{"message": {"content": json.dumps(result)}}]}

    monkeypatch.setattr(llm, "_request", transport)
    return calls


@pytest.mark.parametrize("term, expected", [("2026秋", "comparable_contradiction"),
                                            ("2025秋", "historical_difference"), ("2027春", "historical_difference")])
def test_scoped_factual_evidence_and_provider_provenance(pilot, monkeypatch, term, expected):
    case, anchor, _, witnesses = fixture(pilot, evidence=[
        ("期末考试采用开卷。", term, "full_text_allowed"),
        ("期末考试采用开卷。禁止来源。", term, "prohibited"),
    ])
    calls = mock(monkeypatch)
    report = run(pilot, case).json()
    assert report["state"] == "completed", report
    assert report["finding"] == expected and report["valid"]
    assert report["target"]["source_id"] == anchor and report["target"]["source_term"] == "2026秋"
    row = report["comparisons"][0]["evidence"][0]
    assert row["source_id"] == witnesses[0] and row["quote"] == "期末考试采用开卷" and row["source_version"]
    assert report["provider"]["model"] == llm.GLM_MODEL and report["recommendation"]
    assert run(pilot, case).json()["id"] == report["id"] and len(calls) == 1
    assert status(pilot, case, "contributor").status_code == 403
    with SessionLocal() as db:
        assert db.get(Feedback, case).status == "pending"
        attempt = db.scalar(select(LLMAttempt).where(LLMAttempt.feedback_report_id == report["id"]))
        assert attempt.stage == "feedback_review" and attempt.job_id is None


@pytest.mark.parametrize("quote, expected, kinds", [
    ("我觉得这一章节很难。", "subjective_experience", ["subjective"]),
    ("建议先整理错题。", "learning_advice", ["advice"]),
    ("建议先整理错题，因为期末考试采用闭卷。", "comparable_contradiction", ["advice", "fact"]),
    ("本班期末考试采用闭卷。", "scope_unresolved", ["fact"]),
])
def test_nonfactual_and_unresolved_content(pilot, monkeypatch, quote, expected, kinds):
    case, _, _, _ = fixture(pilot, quote, evidence=[("期末考试采用开卷。", "2026秋", "full_text_allowed")])
    calls = mock(monkeypatch)
    report = run(pilot, case).json()
    assert report["finding"] == expected, report
    assert [item["kind"] for item in report["comparisons"]] == kinds
    assert len(calls) == (1 if len(kinds) == 2 else 0)


@pytest.mark.parametrize("behavior, expected", [
    ("irrelevant", "irrelevant_evidence"), ("quotation", "verification_invalid_output"),
    ("malformed", "verification_invalid_output"), ("overload", "verification_rate_limited"),
    ("timeout", "verification_timeout"),
])
def test_invalid_or_irrelevant_provider_results_hold(pilot, monkeypatch, behavior, expected):
    case, _, _, _ = fixture(pilot, evidence=[("期末考试采用开卷。", "2026秋", "full_text_allowed")])
    calls = mock(monkeypatch, behavior)
    report = run(pilot, case).json()
    assert report.get("reason", report.get("finding")) == expected, report
    with SessionLocal() as db:
        assert db.get(Feedback, case).status == "pending"
    assert run(pilot, case).json()["id"] == report["id"] and len(calls) == 1


def test_shared_origin_holds_and_supplement_requeues(pilot, monkeypatch):
    client, roles = pilot
    case, _, _, _ = fixture(pilot, evidence=[("期末考试采用开卷。", "2026秋", "full_text_allowed")], same_origin=True)
    calls = mock(monkeypatch)
    first = run(pilot, case).json()
    assert first["finding"] == "insufficient" and first["comparisons"][0]["shared_origin_warning"]
    root = f"/api/feedback/{case}"
    assert client.patch(root, headers=roles["reviewer"], json={
        "status": "updated", "handling_note": "缺少实际更正记录"}).status_code == 409
    held = client.patch(root, headers=roles["reviewer"], json={
        "status": "needs_more_evidence", "handling_note": first["recommendation"]}).json()
    assert status(pilot, case).json()["report"]["state"] == "stale"
    assert client.post(root + "/supplements", headers=roles["reader"], json={
        "description": "PRIVATE SUPPLEMENT 仅提供线索", "requested_at": held["handled_at"]}).status_code == 200
    assert run(pilot, case).json()["id"] != first["id"] and len(calls) == 2


@pytest.mark.parametrize("mutation", ["candidate", "answer", "target", "after_save"])
def test_stale_context_never_displays_quotes(pilot, monkeypatch, mutation):
    client, roles = pilot
    case, anchor, answer, witnesses = fixture(pilot, evidence=[("期末考试采用开卷。", "2026秋", "full_text_allowed")])

    def change():
        if mutation == "answer":
            assert client.delete(f"/api/answers/{answer}", headers=roles["reader"]).status_code == 204
        else:
            with SessionLocal.begin() as db:
                db.get(SourceRecord, anchor if mutation == "target" else witnesses[0]).permission = "prohibited"

    async def during():
        await asyncio.to_thread(change)

    mock(monkeypatch, during=None if mutation == "after_save" else during)
    result = run(pilot, case).json()
    if mutation == "after_save":
        assert result["state"] == "completed"
        change()
    else:
        assert result["state"] == "stale"
    saved = status(pilot, case).json()["report"]
    assert saved["state"] == "stale" and "comparisons" not in saved


@pytest.mark.parametrize("reason", ["version_unknown", "incorrect_quote", "evidence_unavailable", "insufficient"])
def test_deterministic_target_holds(pilot, monkeypatch, reason):
    case, anchor, _, _ = fixture(pilot)
    with SessionLocal.begin() as db:
        context = db.get(FeedbackCitationContext, case)
        if reason == "version_unknown":
            context.snapshot = context.snapshot | {"source_version": None}
        elif reason == "incorrect_quote":
            db.get(EvidenceLink, context.evidence_link_id).claim = "被篡改的引用文本"
        elif reason == "evidence_unavailable":
            db.get(SourceRecord, anchor).permission = "prohibited"
    calls = mock(monkeypatch)
    assert run(pilot, case).json()["finding"] == reason and not calls


def test_duplicate_requests_and_pilot_scope(pilot, monkeypatch):
    async def delay():
        await asyncio.sleep(.20)
    case, _, _, _ = fixture(pilot, evidence=[("期末考试采用开卷。", "2026秋", "full_text_allowed")])
    calls = mock(monkeypatch, during=delay)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run(pilot, case).json(), range(2)))
    assert {row["id"] for row in results} == {results[0]["id"]} and len(calls) == 1
    not_enrolled, _, _, _ = fixture(pilot, enrolled=False)
    assert run(pilot, not_enrolled).status_code == 404
    monkeypatch.setattr(review, "settings", replace(review.settings, ai_feedback_review=False))
    assert status(pilot, case).status_code == 404


def test_failed_report_audit_rolls_back_request(pilot, monkeypatch):
    case, _, _, _ = fixture(pilot)
    calls = mock(monkeypatch)

    def fail(session):
        if any(getattr(row, "action", None) == "feedback_verification.request" for row in session.new):
            raise RuntimeError("synthetic feedback transaction failure")

    event.listen(SessionLocal, "before_commit", fail)
    try:
        with pytest.raises(RuntimeError, match="synthetic feedback transaction failure"):
            run(pilot, case)
    finally:
        event.remove(SessionLocal, "before_commit", fail)
    with SessionLocal() as db:
        assert db.scalar(select(FeedbackVerificationReport.id).where(FeedbackVerificationReport.feedback_id == case)) is None
        assert db.get(Feedback, case).status == "pending"
    assert not calls


def test_cloud_endpoint_is_held_without_dispatch(pilot, monkeypatch):
    case, _, _, _ = fixture(pilot, evidence=[("期末考试采用开卷。", "2026秋", "full_text_allowed")])
    calls = mock(monkeypatch)
    monkeypatch.setattr(llm, "settings", replace(llm.settings, ai_base_url="https://open.bigmodel.cn/api/paas/v4"))
    report = run(pilot, case).json()
    assert report["state"] == "unavailable" and report["reason"] == "verification_local_provider_required"
    assert not calls



def test_different_subjective_experiences_remain_nonfactual(pilot, monkeypatch):
    case, _, _, _ = fixture(pilot, "我觉得这章节很难。", evidence=[
        ("我们觉得这章节的难点并不明显。", "2026秋", "full_text_allowed"),
    ])
    calls = mock(monkeypatch)
    report = run(pilot, case).json()
    assert report["finding"] == "subjective_experience" and len(calls) == 1
    assert report["comparisons"][0]["sufficiency"] == "not_compared"


def test_loopback_ollama_reranker_records_mock_provenance(pilot, monkeypatch):
    case, _, _, _ = fixture(pilot, evidence=[("期末考试采用开卷。", "2026秋", "full_text_allowed")])
    calls = mock(monkeypatch)
    batches = []

    class FakeEmbedding:
        model_digest = "mock-bge-digest"

        def __init__(self, client, endpoint, model, dimensions):
            assert "127.0.0.1" in endpoint

        def for_job(self):
            return self

        async def __call__(self, query, candidates):
            batches.append(query)
            return {candidate.source_id: 0.9 for candidate in candidates}

    monkeypatch.setattr(review, "OllamaEmbeddings", FakeEmbedding)
    monkeypatch.setattr(review, "settings", replace(review.settings, embedding_provider="ollama",
                                                    embedding_endpoint="http://127.0.0.1:11434/api/embed"))
    report = run(pilot, case).json()
    assert report["finding"] == "comparable_contradiction" and len(calls) == len(batches) == 1
    assert report["embedding"]["digest"] == "mock-bge-digest"
