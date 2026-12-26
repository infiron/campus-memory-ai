import pytest
from sqlalchemy import select

from app.database import SessionLocal
from app.models import OperationLog, SystemSetting
from test_feedback_supplements import create_case, request_evidence


@pytest.mark.parametrize("legacy", [False, True])
def test_feedback_handling_note_is_private_to_case_history(client, tokens, legacy):
    owner, reviewer, admin, elevated, peer = (
        tokens(role) for role in ("reader_demo", "reviewer_demo", "admin_demo", "super_admin_demo", "contributor_demo")
    )
    case, _ = create_case(client, owner)
    path = f"/api/feedback/{case}"
    note = "中文处理意见\nFake password: SYNTHETIC_REVIEW_PASSWORD\nFake API key: SYNTHETIC_REVIEW_TOKEN"
    timestamp = request_evidence(client, path, reviewer, note)
    actor = client.get("/api/auth/me", headers=reviewer).json()["id"]
    safe = {"status": "needs_more_evidence", "resolution_log_id": None}
    with SessionLocal.begin() as db:
        row = db.scalars(select(OperationLog).where(
            OperationLog.action == "feedback.handle", OperationLog.target_id == str(case)
        )).one()
        event_id = row.id
        assert row.details == safe and row.actor_id == actor and row.result == "success" and row.created_at
        if legacy:
            private = db.scalars(select(SystemSetting).where(SystemSetting.key == f"feedback_handling_note:{event_id}")).one()
            db.delete(private)
            row.details = {**safe, "note": note, "unexpected": {"password": note},
                           "policy": {"secret": note}, "report_id": note,
                           "dispute": {"source_version": note, "category": [note], "next_action": "request_review"}}
        persisted = dict(row.details)

    for administrator in (admin, elevated):
        for query in ({"operation_id": event_id}, {"target_type": "feedback", "target_id": case, "limit": 1}):
            response = client.get("/api/admin/logs", headers=administrator, params=query)
            assert response.status_code == 200
            event, = response.json()["operation_logs"]
            assert event["id"] == event_id
            assert event["details"] == (safe | {"dispute": {"next_action": "request_review"}} if legacy else safe)
            assert "SYNTHETIC_REVIEW" not in response.text

    assert client.get("/api/admin/logs").status_code == 401
    assert client.get("/api/admin/logs", headers=peer).status_code == 403
    assert client.post("/api/auth/logout", headers=elevated).status_code == 204
    assert client.get("/api/admin/logs", headers=elevated).status_code == 401
    assert client.get(path + "/history", headers=peer).status_code == 404
    for role in (owner, reviewer, admin):
        history = client.get(path + "/history", headers=role).json()["results"]
        assert history[-1]["description"] == note
    payload = {"description": "普通中文补充说明。", "requested_at": timestamp}
    assert client.post(path + "/supplements", headers=owner, json=payload).status_code == 200
    assert client.post(path + "/supplements", headers=owner, json=payload).status_code == 200
    assert client.get(path + "/history", headers=owner).json()["results"][0]["description"] == note
    with SessionLocal() as db:
        assert db.get(OperationLog, event_id).details == persisted
