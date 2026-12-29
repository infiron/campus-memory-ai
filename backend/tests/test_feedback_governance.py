from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from sqlalchemy import event, select

from app.database import SessionLocal
from app.models import (
    AIPublication, AIPublicationClaim, AIPublicationClaimEvidence, AIPublicationManifest, AIReviewJob, AIReviewReport,
    AnswerRecord, EvidenceLink, Experience, Feedback, FeedbackGovernanceExecution, OperationLog, SourceRecord, User, utcnow,
)
from app.services import feedback_governance as governance
from app.services.automatic_publication import requires_governance_restore
from test_feedback_verification import fixture, mock, pilot, run, status


@pytest.fixture
def execution(pilot, monkeypatch):
    monkeypatch.setattr(governance, "settings", replace(governance.settings, ai_feedback_auto_governance=True))
    return pilot


def fact_case(execution, **options):
    return fixture(execution, evidence=[("期末考试采用开卷。", "2026秋", "full_text_allowed")], **options)


def read_case(execution, case):
    client, roles = execution
    return next(row for row in client.get("/api/feedback", headers=roles["reader"]).json()["results"]
                if row["id"] == case)


def reply(execution, case):
    client, roles = execution
    old = read_case(execution, case)
    note = {"description": "请核对所指学期的校方材料", "requested_at": old["handled_at"]}
    first = client.post(f"/api/feedback/{case}/supplements", headers=roles["reader"], json=note)
    assert first.status_code == 200
    assert client.post(f"/api/feedback/{case}/supplements", headers=roles["reader"], json=note).status_code == 200


def test_atomic_request_deduplicates_concurrent_runs_and_replies(execution, monkeypatch):
    case, target, _, _ = fact_case(execution)
    calls = mock(monkeypatch)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: run(execution, case).json(), range(2)))
    assert responses[0]["id"] == responses[1]["id"] and len(calls) == 1
    first = status(execution, case).json()["report"]
    receipt = first["governance"][0]
    assert receipt["action"] == "request_evidence" and receipt["target_id"] == target
    assert run(execution, case).json()["governance"] == [receipt]
    assert read_case(execution, case)["status"] == "needs_more_evidence"
    with SessionLocal() as db:
        row = db.get(FeedbackGovernanceExecution, receipt["id"])
        assert row.cycle == 0 and row.evidence and row.target_version and row.execution_key
        logs = list(db.scalars(select(OperationLog).where(
            OperationLog.target_id == str(case), OperationLog.action.in_(["feedback.handle", "feedback_governance.request_evidence"])
        )))
        assert len(logs) == 2 and all(log.actor_id is None and log.details["actor_type"] == "system" for log in logs)
    reply(execution, case)
    assert read_case(execution, case)["status"] == "pending"
    second = run(execution, case).json()
    assert second["id"] != first["id"] and second["governance"][0]["id"] != receipt["id"] and len(calls) == 2
    assert run(execution, case).json()["governance"] == second["governance"]


def test_default_off_and_existing_manual_request(pilot, monkeypatch):
    client, roles = pilot
    case, _, _, _ = fact_case(pilot)
    mock(monkeypatch)
    report = run(pilot, case).json()
    assert report["finding"] == "comparable_contradiction" and report["governance"] == []
    response = client.patch(f"/api/feedback/{case}", headers=roles["reviewer"],
        json={"status": "needs_more_evidence", "handling_note": report["recommendation"]})
    assert response.status_code == 200 and read_case(pilot, case)["status"] == "needs_more_evidence"
    reply(pilot, case)
    assert read_case(pilot, case)["status"] == "pending"


@pytest.mark.parametrize("failure", ["overload", "malformed", "irrelevant", "unverified", "revoked", "revision", "deleted"])
def test_unverified_stale_or_failed_findings_cannot_execute(execution, monkeypatch, failure):
    import asyncio
    client, roles = execution
    if failure == "unverified":
        case, target, answer, _ = fixture(execution)
    else:
        case, target, answer, _ = fact_case(execution)

    def change():
        if failure == "deleted":
            assert client.delete(f"/api/answers/{answer}", headers=roles["reader"]).status_code == 204
        else:
            with SessionLocal.begin() as db:
                row = db.get(SourceRecord, target)
                if failure == "revoked":
                    row.permission = "prohibited"
                else:
                    row.content_excerpt += "内容已经改变。"

    async def during():
        await asyncio.to_thread(change)

    change_after_dispatch = failure in {"deleted", "revoked", "revision"}
    mock(monkeypatch, failure, during=during if change_after_dispatch else None)
    report = run(execution, case).json()
    if change_after_dispatch:
        assert report["state"] == "stale"
    assert report["governance"] == [] and read_case(execution, case)["status"] == "pending"
    assert run(execution, case, "reader").status_code == 403


def test_failed_receipt_rolls_back_feedback_and_audit(execution, monkeypatch):
    case, _, _, _ = fact_case(execution)
    mock(monkeypatch)

    def fail(session, _flush_context, _instances):
        if any(isinstance(row, FeedbackGovernanceExecution) for row in session.new):
            raise RuntimeError("synthetic governance failure")

    event.listen(SessionLocal, "before_flush", fail)
    try:
        with pytest.raises(RuntimeError, match="synthetic governance failure"):
            run(execution, case)
    finally:
        event.remove(SessionLocal, "before_flush", fail)
    with SessionLocal() as db:
        assert db.get(Feedback, case).status == "pending"
        assert db.scalar(select(FeedbackGovernanceExecution.id).where(FeedbackGovernanceExecution.feedback_id == case)) is None
        assert db.scalar(select(OperationLog.id).where(OperationLog.target_id == str(case),
            OperationLog.action.in_(["feedback.handle", "feedback_verification.result", "feedback_governance.request_evidence"]))) is None


def dependency_fixture(execution):
    case, target, answer_id, witnesses = fact_case(execution)
    with SessionLocal.begin() as db:
        source = db.get(SourceRecord, target)
        contributor = db.scalar(select(User.id).where(User.username == "contributor_demo"))
        exp = Experience(course_id=source.course_id, term=source.term, raw_text="期末考试采用闭卷。",
                         submitter_id=contributor, status="published", demo_data=True, confirmed=True,
                         publication_authorized_at=utcnow())
        db.add(exp)
        db.flush()
        dependent = SourceRecord(source_code=source.source_code + "G", title="合成依赖测试", experience_id=exp.id,
            course_id=source.course_id, school=source.school, term=source.term, content_excerpt=exp.raw_text,
            status="active", demo_data=True, permission="full_text_allowed")
        job = AIReviewJob(experience_id=exp.id, policy_version="synthetic-fixture", revision=0,
                          submission_version="fixture", state="completed")
        db.add_all([dependent, job])
        db.flush()
        report = AIReviewReport(job_id=job.id, assessment="support", reason="fixture", severity="low",
                                recommendation="publish", snapshot=[], findings=[])
        db.add(report)
        db.flush()
        publication = AIPublication(experience_id=exp.id, report_id=report.id,
                                     course_id=source.course_id, course_version=exp.course.version)
        db.add(publication)
        db.flush()
        db.add(AIPublicationManifest(publication_id=publication.id, factual_claim_count=1, policy_version="fixture"))
        db.flush()
        claim = AIPublicationClaim(publication_id=publication.id, claim_id=1, span_start=0, span_end=8, scope={})
        db.add(claim)
        db.flush()
        for origin, item in enumerate([source, db.get(SourceRecord, witnesses[0])], 1):
            db.add(AIPublicationClaimEvidence(claim_row_id=claim.id, source_id=item.id, origin_id=origin,
                source_updated_at=item.updated_at, source_fingerprint="fixture"))
        owner = db.get(AnswerRecord, answer_id).user_id
        saved = AnswerRecord(user_id=owner, course_id=source.course_id, term=source.term, question="旧合成提问",
                             answer_text="旧合成回答")
        db.add(saved)
        db.flush()
        db.add(EvidenceLink(answer_id=saved.id, source_id=dependent.id, claim=dependent.content_excerpt))
        return case, source.id, dependent.id, exp.id, publication.id, saved.id


def test_independent_dependency_failure_suspends_and_requires_admin_restore(execution, monkeypatch):
    client, roles = execution
    case, target, dependent, experience, pub, saved = dependency_fixture(execution)
    calls = mock(monkeypatch)
    history = f"/api/answers/{saved}"
    assert not client.get(history, headers=roles["reader"]).json()["evidence_unavailable"]
    with SessionLocal.begin() as db:
        db.get(SourceRecord, target).permission = "prohibited"
    report = run(execution, case).json()
    assert report["finding"] == "evidence_unavailable" and not calls
    assert [row["action"] for row in report["governance"]] == ["suspend"]
    assert run(execution, case).json()["governance"] == report["governance"]
    with SessionLocal() as db:
        assert db.get(AIPublication, pub).suspended_at and requires_governance_restore(db, experience)
        assert db.get(Experience, experience).status == "pending_review"
        assert db.get(SourceRecord, dependent).status == "withdrawn"
        receipt = db.get(FeedbackGovernanceExecution, report["governance"][0]["id"])
        assert receipt.publication_id == pub and len(receipt.evidence) == 2
        course = db.get(Experience, experience).course_id
    assert dependent not in {row["id"] for row in client.get("/api/search", params={"course_id": course}).json()["results"]}
    qa = client.post("/api/qa", headers=roles["reader"], json={"course_id": course, "term": "2026秋",
        "question": "期末考试采用什么形式？"}).json()
    assert dependent not in {row["id"] for row in qa["citations"]}
    assert client.get(history, headers=roles["reader"]).json()["evidence_unavailable"]
    url = f"/api/experiences/{experience}/review"
    data = {"action": "approve", "claim_group": "期末考试形式", "reason": "管理员核对恢复依据"}
    assert client.post(url, headers=roles["reviewer"], json=data).status_code == 403
    assert client.post(url, headers=roles["admin"], json=data | {"reason": ""}).status_code == 422
    restored = client.post(url, headers=roles["admin"], json=data)
    assert restored.status_code == 200, restored.text
    with SessionLocal() as db:
        assert not requires_governance_restore(db, experience)


def test_model_contradiction_alone_never_suspends_an_eligible_publication(execution, monkeypatch):
    case, _, _, experience, pub, _ = dependency_fixture(execution)
    mock(monkeypatch)
    result = run(execution, case).json()
    assert [row["action"] for row in result["governance"]] == ["request_evidence"]
    with SessionLocal() as db:
        assert db.get(AIPublication, pub).suspended_at is None
        assert db.get(Experience, experience).status == "published"
