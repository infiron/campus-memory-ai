import asyncio

from sqlalchemy import select

from app.audit_privacy import audit_details
from app.models import OperationLog
from app.services import ai_review
from test_ai4_decisions import actions, verified_submission
from test_ai3_verification import compare, verifying
from test_ai2_claims import structured
from test_ai_review import pilot


def test_ai4_projection_validates_attribution_and_policy():
    for action in ("ai4.publish", "ai4.suspend", "ai4.recommendation"):
        assert audit_details(action, {
            "report_id": 7, "revision": 2, "policy": "synthetic-mixed-decision-v1",
            "reason": "private@example.org",
        }) == {"report_id": 7, "revision": 2, "policy": "synthetic-mixed-decision-v1"}
        for invalid in ("7", True, -1, {"secret": "private"}):
            assert audit_details(action, {"report_id": invalid, "policy": "private@example.org"}) == {}


def test_publication_and_suspension_project_the_stored_report(actions):
    client, sessions, roles = actions
    exp_id, sources = verified_submission(actions)
    assert asyncio.run(ai_review.process_one(verifier=compare))
    for source in sources:
        assert client.put(f"/api/sources/{source}/permission", headers=roles["admin"], json={
            "permission": "link_only", "reason": "合成隐私标记",
        }).status_code == 200
    params = {"target_type": "experience", "target_id": exp_id}
    response = client.get("/api/admin/logs", headers=roles["admin"], params=params)
    assert response.status_code == 200
    events = {row["action"]: row for row in response.json()["operation_logs"]}
    with sessions() as db:
        for action in ("ai4.publish", "ai4.suspend"):
            stored = db.scalar(select(OperationLog).where(
                OperationLog.action == action, OperationLog.target_id == str(exp_id)))
            assert stored and stored.actor_id is None
            projected = events[action]
            assert projected["id"] == stored.id
            assert projected["created_at"] and projected["result"] == stored.result
            assert projected["details"]["report_id"] == stored.details["report_id"]
            assert projected["details"]["policy"] == stored.details["policy"]
            assert "reason" not in projected["details"]
        assert events["ai4.publish"]["details"]["report_id"] == events["ai4.suspend"]["details"]["report_id"]
    assert client.get("/api/admin/logs", headers=roles["reviewer"], params=params).status_code == 403
