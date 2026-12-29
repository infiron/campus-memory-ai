from base64 import urlsafe_b64encode
from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
import json
from threading import Barrier
import time

from sqlalchemy import create_engine, inspect, text

from app import database, security
from app.database import SessionLocal
from app.models import OperationLog, User
from app.audit_privacy import domain_details


USERS = "/api/admin/users"


def create_test_user(username, roles):
    with SessionLocal() as db:
        user = User(username=username, display_name=username, roles=roles, password_hash=security.hash_password("demo123!"))
        db.add(user)
        db.commit()
        return user.id


def account(client, headers, user_id):
    return next(row for row in client.get(USERS, headers=headers).json()["results"] if row["id"] == user_id)


def change_status(client, headers, user_id, active, version, reason="验收账号启停"):
    return client.patch(f"{USERS}/{user_id}/status", headers=headers,
                        json={"active": active, "expected_version": version, "reason": reason})


def old_token(user_id):
    def b64(value):
        return urlsafe_b64encode(value).decode().rstrip("=")

    body = b64(json.dumps({"sub": user_id, "exp": int(time.time()) + 300}).encode())
    signature = b64(hmac.new(security.settings.secret_key.encode(), body.encode(), hashlib.sha256).digest())
    return {"Authorization": f"Bearer {body}.{signature}"}


def test_both_admin_levels_manage_non_admin_accounts_and_revoke_existing_sessions(client, tokens):
    ordinary, elevated, reviewer = (tokens(name) for name in ("admin_demo", "super_admin_demo", "reviewer_demo"))
    username = "account_status_reader"
    target = create_test_user(username, ["reader"])
    existing = tokens(username)
    legacy = old_token(target)
    assert client.get("/api/auth/me", headers=legacy).status_code == 401
    assert account(client, ordinary, target)["can_change_status"] is True
    assert account(client, elevated, target)["can_change_status"] is True
    assert change_status(client, reviewer, target, False, 0).status_code == 403
    assert change_status(client, ordinary, target, False, 0, reason="  ").status_code == 422
    invalid = client.patch(f"{USERS}/{target}/status", headers=ordinary,
                           json={"active": "false", "reason": "状态格式验收"})
    assert invalid.status_code == 422

    disabled = change_status(client, ordinary, target, False, 0, reason="  按申请暂停账号  ")
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["active"] is False
    assert disabled.json()["status_version"] == 1
    assert client.get("/api/auth/me", headers=existing).status_code == 401
    assert client.post("/api/auth/login", json={"username": username, "password": "demo123!"}).status_code == 401
    assert change_status(client, ordinary, target, False, 0).json()["status_version"] == 1

    enabled = change_status(client, elevated, target, True, 1)
    assert enabled.json()["active"] is True
    assert enabled.json()["status_version"] == 2
    assert client.get("/api/auth/me", headers=existing).status_code == 401
    assert client.get("/api/auth/me", headers=legacy).status_code == 401
    freshly_signed_in = tokens(username)
    assert client.get("/api/auth/me", headers=freshly_signed_in).json()["id"] == target

    assert change_status(client, elevated, target, False, 2).json()["active"] is False
    assert change_status(client, ordinary, target, True, 3).json()["active"] is True
    assert client.get("/api/auth/me", headers=freshly_signed_in).status_code == 401
    assert change_status(client, ordinary, target, False, 2).status_code == 409
    assert account(client, ordinary, target)["roles"] == ["ordinary_user"]
    logs = client.get("/api/admin/logs", headers=elevated, params={"target_type": "user", "target_id": target})
    operations = logs.json()["operation_logs"]
    assert [entry["action"] for entry in operations] == ["user.status.update"] * 4
    assert operations[-1]["details"] == {
        "old_active": True, "new_active": False,
    }
    with SessionLocal() as db:
        operation = db.get(OperationLog, operations[-1]["id"])
        assert operation.target_id == str(target)
        assert operation.actor_id == client.get("/api/auth/me", headers=ordinary).json()["id"]
        assert domain_details(db, operation) == {
            "old_active": True, "new_active": False, "reason": "按申请暂停账号",
        }


def test_admin_account_status_requires_super_admin_and_super_admin_is_protected(client, tokens):
    ordinary, elevated = (tokens(name) for name in ("admin_demo", "super_admin_demo"))
    target = create_test_user("account_status_admin", ["reader", "admin"])
    administrators = {row["username"]: row for row in client.get(USERS, headers=elevated).json()["results"]}
    assert account(client, ordinary, target)["can_change_status"] is False
    assert account(client, elevated, target)["can_change_status"] is True
    assert change_status(client, ordinary, target, False, 0).status_code == 403
    assert change_status(client, ordinary, administrators["admin_demo"]["id"], False, 0).status_code == 403
    super_id = administrators["super_admin_demo"]["id"]
    assert account(client, elevated, super_id)["can_change_status"] is False
    assert change_status(client, elevated, super_id, False, 0).status_code == 403
    assert account(client, elevated, super_id)["active"] is True

    token = tokens("account_status_admin")
    assert client.get(USERS, headers=token).status_code == 200
    assert change_status(client, elevated, target, False, 0).status_code == 200
    assert client.get(USERS, headers=token).status_code == 401
    assert change_status(client, ordinary, target, True, 1).status_code == 403
    assert change_status(client, elevated, target, True, 1).status_code == 200
    assert client.get(USERS, headers=token).status_code == 401
    assert client.get(USERS, headers=tokens("account_status_admin")).status_code == 200


def test_concurrent_retries_invalidate_sessions_once_and_record_one_change(client, tokens):
    ordinary, elevated = (tokens(name) for name in ("admin_demo", "super_admin_demo"))
    target = create_test_user("account_status_concurrent", ["reader"])
    ready = Barrier(2)

    def disable(admin):
        ready.wait(timeout=5)
        return change_status(client, admin, target, False, 0)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = [future.result(timeout=10) for future in [executor.submit(disable, ordinary), executor.submit(disable, elevated)]]
    assert all(response.status_code == 200 and response.json()["status_version"] == 1 for response in results)
    logs = client.get("/api/admin/logs", headers=elevated, params={"target_type": "user", "target_id": target})
    assert len(logs.json()["operation_logs"]) == 1


def test_session_version_migrates_existing_active_and_inactive_accounts(tmp_path, monkeypatch):
    backend = create_engine(f"sqlite:///{(tmp_path / 'legacy_accounts.db').as_posix()}")
    monkeypatch.setattr(database, "engine", backend)
    try:
        with backend.begin() as connection:
            connection.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, active BOOLEAN NOT NULL)"))
            connection.execute(text("INSERT INTO users VALUES (1, 1), (2, 0)"))
        database.ensure_schema_compatibility()
        database.ensure_schema_compatibility()
        column = next(column for column in inspect(backend).get_columns("users") if column["name"] == "session_version")
        assert column["nullable"] is False
        with backend.connect() as connection:
            assert connection.execute(text("SELECT id, active, session_version FROM users ORDER BY id")).all() == [
                (1, 1, 0), (2, 0, 0),
            ]
    finally:
        backend.dispose()
