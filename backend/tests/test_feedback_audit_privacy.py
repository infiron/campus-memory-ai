import pytest
from sqlalchemy import select

from app.database import SessionLocal
from app.models import OperationLog, SystemSetting
from test_feedback_supplements import create_case, request_evidence


@pytest.mark.parametrize("legacy", [False, True])
def test_feedback_supplement_text_is_private_to_authorized_history(client, tokens, legacy):
    owner, reviewer, admin, super_admin, peer = (
        tokens(role) for role in ("reader_demo", "reviewer_demo", "admin_demo", "super_admin_demo", "contributor_demo")
    )
    record, original = create_case(client, owner)
    path = f"/api/feedback/{record}"
    stamp = request_evidence(client, path, reviewer, "请补充合成证据位置。")
    text = "合成反馈第一行\nPassword: FAKE_PASSWORD_ALPHA\nAPI key: FAKE_TOKEN_BETA，课程资料说明。"
    payload = {"description": text, "requested_at": stamp}
    assert client.post(path + "/supplements", headers=owner, json=payload).status_code == 200

    with SessionLocal.begin() as db:
        row = db.scalars(select(OperationLog).where(
            OperationLog.action == "feedback.supplement", OperationLog.target_id == str(record)
        )).one()
        event_id = row.id
        safe = {"status": "pending", "previous_status": "needs_more_evidence", "requested_at": stamp}
        assert row.details == safe
        assert row.actor_id == client.get("/api/auth/me", headers=owner).json()["id"]
        assert row.result == "success" and row.created_at
        if legacy:
            private = db.scalars(select(SystemSetting).where(
                SystemSetting.key == f"feedback_supplement_description:{event_id}"
            )).one()
            db.delete(private)
            row.details = safe | {"description": text, "unexpected_field": "FAKE_TOKEN_BETA"}
        persisted = dict(row.details)

    for role in (admin, super_admin):
        for query in ({"operation_id": event_id}, {"target_type": "feedback", "target_id": record, "limit": 1}):
            audit = client.get("/api/admin/logs", headers=role, params=query)
            assert audit.status_code == 200
            row, = audit.json()["operation_logs"]
            assert row["id"] == event_id and row["details"] == safe
            assert "FAKE_PASSWORD_ALPHA" not in audit.text and "FAKE_TOKEN_BETA" not in audit.text

    assert client.get("/api/admin/logs").status_code == 401
    assert client.get("/api/admin/logs", headers=peer).status_code == 403
    assert client.post("/api/auth/logout", headers=super_admin).status_code == 204
    assert client.get("/api/admin/logs", headers=super_admin).status_code == 401
    assert client.get(path + "/history", headers=peer).status_code == 404
    for role in (owner, reviewer, admin):
        events = client.get(path + "/history", headers=role).json()["results"]
        assert [event["description"] for event in events if event["type"] == "supplement"] == [text]
    assert client.post(path + "/supplements", headers=owner, json=payload).status_code == 200
    assert client.post(path + "/supplements", headers=owner,
                       json=payload | {"description": "不同的合成补充说明"}).status_code == 409
    listing = client.get("/api/feedback", headers=owner).json()["results"]
    assert next(item for item in listing if item["id"] == record)["description"] == original
    with SessionLocal() as db:
        assert db.get(OperationLog, event_id).details == persisted
