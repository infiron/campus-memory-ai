import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
import json

import pytest
from sqlalchemy import event, select

from app.database import SessionLocal
from app.models import AIWorkflowTask, CourseApplication, Feedback, FeedbackGovernanceExecution, OperationLog, SourceRecord, utcnow
from app.services import course_verification as course, feedback_governance as governance, llm, workflow_queue as queue
from test_course_verification import fake_result, fields, official, root
from test_feedback_verification import fixture, mock, pilot


@pytest.fixture
def workflow(pilot, monkeypatch):
    client, roles = pilot
    roles = roles | {"contributor": workflow_token(client, "contributor")}
    monkeypatch.setattr(queue, "settings", replace(queue.settings, ai_workflow_orchestration=True))
    monkeypatch.setattr(course, "settings", replace(course.settings, ai_course_review=True, ai_course_auto_execution=True))
    monkeypatch.setattr(governance, "settings", replace(governance.settings, ai_feedback_auto_governance=True))
    with SessionLocal.begin() as db:
        for task in db.scalars(select(AIWorkflowTask).where(AIWorkflowTask.state.in_(("queued","running")))):
            task.state = "stale"
    return client, roles


def workflow_token(client, role):
    response = client.post("/api/auth/login", json={"username": role + "_demo", "password": "demo123!"})
    assert response.status_code == 200
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def process():
    assert asyncio.run(queue.process_one())


def task(kind, target):
    with SessionLocal() as db:
        return queue.latest_task(db, kind, target)


def submit_course(workflow, raw):
    client, roles = workflow
    created = client.post("/api/course-applications", headers=roles["contributor"], json=raw)
    assert created.status_code == 201, created.text
    draft = created.json()
    url = root(draft) + "/submit"
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.post(url, headers=roles["contributor"],
                                                        json={"version": draft["version"]}), range(2)))
    assert sorted(row.status_code for row in responses) == [200, 409]
    return next(row.json() for row in responses if row.status_code == 200)


def test_course_intake_waits_for_authorized_evidence_then_approves(workflow, monkeypatch, suffix="AI8-READY"):
    raw = fields(suffix)
    item = submit_course(workflow, raw)
    with SessionLocal() as db:
        assert len(list(db.scalars(select(AIWorkflowTask.id).where(
            AIWorkflowTask.kind == "course_application", AIWorkflowTask.target_id == item["id"])))) == 1
    process()
    assert task("course_application", item["id"]).reason == "authorized_evidence_required"
    official(workflow, item, raw)
    calls = []

    async def transport(profile, payload, timeout):
        calls.append(payload)
        return {"model":profile.model, "choices":[{"message":{"content":json.dumps(fake_result(payload["messages"]))}}]}

    monkeypatch.setattr(llm, "_request", transport)
    process()
    assert len(calls) == 1 and task("course_application", item["id"]).state == "completed"
    with SessionLocal() as db:
        assert db.get(CourseApplication, item["id"]).status == "approved"
        log = db.scalar(select(OperationLog).where(OperationLog.target_id == str(item["id"]),
            OperationLog.action == "course_application.auto_approved"))
        assert log.actor_id is None


def feedback_case(workflow):
    return fixture(workflow, evidence=[("期末考试采用开卷。", "2026秋", "full_text_allowed")])


def reply(workflow, target):
    client, roles = workflow
    row = next(item for item in client.get("/api/feedback", headers=roles["reader"]).json()["results"]
               if item["id"] == target)
    data = {"requested_at":row["handled_at"], "description":"补充可核对的校方线索"}
    endpoint = f"/api/feedback/{target}/supplements"
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.post(endpoint, headers=roles["reader"], json=data), range(2)))
    assert all(response.status_code == 200 for response in responses)


def test_feedback_recovers_lease_and_escalates_same_gap(workflow, monkeypatch):
    case, _, _, _ = feedback_case(workflow)
    calls = mock(monkeypatch)
    claimed = queue._claim()
    assert claimed.target == case
    with SessionLocal.begin() as db:
        db.get(AIWorkflowTask, claimed.id).lease_until = utcnow() - timedelta(seconds=1)
    process()
    assert task("feedback", case).attempts == 2
    reply(workflow, case)
    process()
    assert len(calls) == 2
    assert task("feedback", case).reason == "supplement_unchanged"
    with SessionLocal() as db:
        receipts = list(db.scalars(select(FeedbackGovernanceExecution).where(
            FeedbackGovernanceExecution.feedback_id == case)))
        assert len(receipts) == 1 and db.get(Feedback, case).status == "pending"
        assert receipts[0].action == "request_evidence"
    client, roles = workflow
    assert client.get("/api/ai-workflow/exceptions", headers=roles["reader"]).status_code == 403
    cases = client.get("/api/ai-workflow/exceptions", headers=workflow_token(client, "super_admin")).json()["exceptions"]
    assert any(row["target_id"] == case and row["reason"] == "supplement_unchanged" for row in cases)


def test_provider_failure_never_consumes_supplement_and_revocation_stales(workflow, monkeypatch):
    case, anchor, _, _ = feedback_case(workflow)
    calls = mock(monkeypatch, "timeout")
    process()
    row = task("feedback", case)
    assert row.state == "queued" and row.reason == "verification_timeout" and len(calls) == 1
    with SessionLocal.begin() as db:
        db.get(AIWorkflowTask, row.id).available_at = utcnow()
        db.get(SourceRecord, anchor).permission = "prohibited"
    process()
    assert task("feedback", case).state == "stale" and len(calls) == 1
    with SessionLocal() as db:
        assert db.get(Feedback, case).status == "pending"
        assert db.scalar(select(FeedbackGovernanceExecution.id).where(
            FeedbackGovernanceExecution.feedback_id == case)) is None


def test_task_intake_rolls_back_with_event(workflow):
    client, roles = workflow
    created = client.post("/api/course-applications", headers=roles["contributor"], json=fields("ROLLBACK-AI8")).json()

    def fail(session, _flush_context, _instances):
        if any(isinstance(row, AIWorkflowTask) for row in session.new):
            raise RuntimeError("fixture task rollback")

    event.listen(SessionLocal, "before_flush", fail)
    try:
        with pytest.raises(RuntimeError, match="fixture task rollback"):
            client.post(root(created) + "/submit", headers=roles["contributor"], json={"version":created["version"]})
    finally:
        event.remove(SessionLocal, "before_flush", fail)
    with SessionLocal() as db:
        assert db.get(CourseApplication, created["id"]).status == "draft"
    assert task("course_application", created["id"]) is None


def test_appeal_is_owner_only_and_keeps_original_decision(workflow):
    client, roles = workflow
    case, _, _, _ = feedback_case(workflow)
    result = client.patch(f"/api/feedback/{case}", headers=roles["reviewer"],
        json={"status":"maintained", "handling_note":"合成原有处理结论"})
    assert result.status_code == 200, result.text
    owner_cases = client.get("/api/ai-workflow/appeals", headers=roles["reader"]).json()["decisions"]
    decision = next(item for item in owner_cases if item["target_id"] == case and item["workflow"] == "feedback")
    body = {"decision_id":decision["id"], "reason":"请重新核对本次合成决定依据"}
    url = "/api/ai-workflow/appeals"
    assert client.post(url, headers=roles["contributor"], json=body).status_code == 404
    first = client.post(url, headers=roles["reader"], json=body)
    assert first.status_code == 201, first.text
    aid = first.json()["id"]
    assert client.post(url, headers=roles["reader"], json=body).json()["id"] == aid
    action = {"outcome":"restoration_review","reason":"仅建议复核实际恢复条件"}
    assert client.patch(f"{url}/{aid}", headers=roles["reviewer"], json=action).status_code == 403
    assert client.patch(f"{url}/{aid}", headers=roles["admin"], json=action).status_code == 403
    resolved = client.patch(f"{url}/{aid}", headers=workflow_token(client, "super_admin"), json=action)
    assert resolved.status_code == 200, resolved.text
    with SessionLocal() as db:
        assert db.get(Feedback, case).status == "maintained"
        assert "note" not in db.get(OperationLog, decision["id"]).details
    history = client.get(f"/api/feedback/{case}/history", headers=roles["reader"]).json()["results"]
    assert history[-1]["description"] == "合成原有处理结论"


def test_feedback_cap_two_distinct_gaps_survives_new_reply(workflow, monkeypatch):
    case, anchor, _, witnesses = feedback_case(workflow)
    calls = mock(monkeypatch)
    process()
    with SessionLocal.begin() as db:
        db.get(SourceRecord, witnesses[0]).term = "2025秋"
    reply(workflow, case)
    process()
    with SessionLocal.begin() as db:
        target = db.get(SourceRecord, anchor)
        witness = db.get(SourceRecord, witnesses[0])
        witness.term = target.term
        witness.experience.submitter_id = target.experience.submitter_id
    reply(workflow, case)
    process()
    assert len(calls) == 3 and task("feedback", case).reason == "supplement_limit"
    with SessionLocal() as db:
        assert db.get(Feedback, case).status == "pending"
        rows = list(db.scalars(select(FeedbackGovernanceExecution).where(
            FeedbackGovernanceExecution.feedback_id == case, FeedbackGovernanceExecution.action == "request_evidence")))
        assert len(rows) == 2 and len({row.cycle for row in rows}) == 2
