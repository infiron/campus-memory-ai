import asyncio

from sqlalchemy import select

from app.database import SessionLocal
from app.models import OperationLog
from app.services import ai_review
from test_ai4_decisions import actions, verified_submission
from test_ai3_verification import compare, verifying
from test_ai2_claims import structured
from test_ai_review import pilot
from test_phase6a_remaining_writes import test_appeal_committed_replays_keep_one_open_and_resolution_audit as exercise_appeal
from test_ai_credibility import credibility
from test_ai42_mixed import mixed
from test_fi2_qa import test_validated_claim_snapshot_and_revocation_during_rerank as exercise_activation


def compare_event(client, admin, action, fields, sessions=SessionLocal):
    with sessions() as db:
        stored = db.scalar(select(OperationLog).where(OperationLog.action == action))
        assert stored
        expected = {key: stored.details[key] for key in fields}
        operation_id = stored.id
    response = client.get("/api/admin/logs", headers=admin, params={"operation_id": operation_id})
    assert response.status_code == 200
    projected = response.json()["operation_logs"][0]["details"]
    assert {key: projected.get(key) for key in fields} == expected
    assert "reason" not in projected
    with sessions() as db:
        assert {key: db.get(OperationLog, operation_id).details[key] for key in fields} == expected


def test_activation_projection_keeps_rule_provenance(credibility, monkeypatch):
    exercise_activation(credibility, monkeypatch, False)
    client, sessions, roles = credibility
    compare_event(client, roles["admin"], "ai_credibility.activate", ("source_id", "report_id", "confirmation_ids", "rule_version"), sessions)




def test_workflow_projection_keeps_decision_context(client, tokens, monkeypatch):
    exercise_appeal(client, tokens, monkeypatch)
    admin = tokens("admin_demo")
    compare_event(client, admin, "workflow_appeal.open", ("workflow", "decision_id", "target_id"))
    compare_event(client, admin, "workflow_appeal.resolve", ("workflow", "outcome", "decision_id", "target_id"))


def test_ai_review_projection_keeps_policy_version(actions):
    client, sessions, roles = actions
    exp_id, _ = verified_submission(actions)
    assert asyncio.run(ai_review.process_one(verifier=compare))
    with sessions() as db:
        stored = db.scalar(select(OperationLog).where(
            OperationLog.action == "ai_review.completed", OperationLog.target_id == str(exp_id)))
        assert stored and stored.details["policy_version"]
        policy = stored.details["policy_version"]
    events = client.get("/api/admin/logs", headers=roles["admin"], params={
        "target_type": "experience", "target_id": exp_id,
    }).json()["operation_logs"]
    event = next(row for row in events if row["action"] == "ai_review.completed")
    assert event["details"].get("policy_version") == policy
