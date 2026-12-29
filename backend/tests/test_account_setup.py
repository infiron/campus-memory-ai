from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier

from sqlalchemy import create_engine, inspect, text

from app import database
from app.database import SessionLocal
from app.models import User, utcnow
from app.services.account_setup import setup_token_digest


USERS = "/api/admin/users"
SETUP = "/api/auth/setup-password"
PASSWORD = "Account setup acceptance password"


def invite(client, admin, username, roles):
    response = client.post(USERS, headers=admin, json={"username": username, "roles": roles})
    assert response.status_code == 201, response.text
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()


def login(client, username, password=PASSWORD):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def redeem(client, token, password=PASSWORD):
    return client.post(SETUP, json={"token": token, "password": password})


def test_invite_grants_and_first_sign_in_use_a_single_use_secret(client, tokens):
    ordinary, elevated, reviewer = (tokens(name) for name in ("admin_demo", "super_admin_demo", "reviewer_demo"))
    username = "invite_reader"
    assert client.post(USERS, headers=reviewer, json={"username": username}).status_code == 403
    assert client.post(USERS, headers=ordinary, json={"username": username, "roles": ["admin"]}).status_code == 403
    assert client.post(USERS, headers=elevated, json={"username": username, "roles": ["super_admin"]}).status_code == 403
    assert client.post(USERS, headers=elevated, json={"username": "super_admin_demo"}).status_code == 422
    response = client.post(USERS, headers=ordinary, json={"username": username})
    assert response.status_code == 201
    assert response.headers["Cache-Control"] == "no-store"
    invite_data = response.json()
    invited, token = invite_data["user"], invite_data["setup_token"]
    assert invited["password_setup_pending"] is True
    assert invited["roles"] == ["ordinary_user"]
    assert invited["display_name"] == username
    assert invited["can_reissue_setup"] is True
    expiry = datetime.fromisoformat(invite_data["expires_at"]).replace(tzinfo=None)
    assert timedelta(hours=23, minutes=59) < expiry - utcnow() <= timedelta(hours=24)
    assert client.post(USERS, headers=ordinary, json={"username": f" {username} "}).status_code == 409
    assert login(client, username).status_code == 401
    with SessionLocal() as db:
        target = db.get(User, invited["id"])
        assert target.roles == ["ordinary_user"]
        assert target.setup_token_digest == setup_token_digest(token)
        assert target.password_hash == ""

    assert token not in client.get(USERS, headers=ordinary).text
    assert redeem(client, token, "too short").status_code == 422
    result = redeem(client, token)
    assert result.status_code == 200, result.text
    assert result.json() == {"username": username}
    assert redeem(client, token).status_code == 410
    identity = login(client, username).json()
    assert identity["user"]["id"] == invited["id"]
    bearer = {"Authorization": f"Bearer {identity['access_token']}"}
    course = client.get("/api/courses").json()[0]
    draft = client.post("/api/experiences", headers=bearer, json={
        "course_id": course["id"], "term": "2026秋", "raw_text": "合成测试：按章节整理复习记录和练习疑问。",
    })
    assert draft.status_code == 200 and draft.json()["experience"]["status"] == "draft"
    application = client.post("/api/course-applications", headers=bearer, json={})
    assert application.status_code == 201 and application.json()["status"] == "draft"
    with SessionLocal() as db:
        target = db.get(User, invited["id"])
        assert target.password_hash and target.password_hash != PASSWORD
        assert not target.password_setup_pending
        assert target.roles == ["ordinary_user"]
        assert target.setup_token_digest is None and target.setup_expires_at is None
    assert client.post(f"{USERS}/{invited['id']}/setup-link", headers=ordinary).status_code == 409
    logs = client.get("/api/admin/logs", headers=elevated, params={"target_type": "user", "target_id": invited["id"]})
    assert token not in logs.text and PASSWORD not in logs.text
    assert [row["action"] for row in logs.json()["operation_logs"]] == ["user.setup.complete", "user.create"]
    assert client.get("/api/admin/metrics", headers={
        "Authorization": f"Bearer {login(client, username).json()['access_token']}",
    }).status_code == 403


def test_expiry_and_reissue_invalidate_previous_setup_links(client, tokens):
    ordinary, elevated = (tokens(name) for name in ("admin_demo", "super_admin_demo"))
    info = invite(client, elevated, "invite_admin", ["admin"])
    user_id = info["user"]["id"]
    expired = info["setup_token"]
    path = f"{USERS}/{user_id}/setup-link"
    assert client.post(path, headers=ordinary).status_code == 403
    with SessionLocal() as db:
        target = db.get(User, user_id)
        target.setup_expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    assert redeem(client, expired).status_code == 410
    renewed = client.post(path, headers=elevated)
    assert renewed.status_code == 200 and renewed.headers["Cache-Control"] == "no-store"
    replaced = renewed.json()["setup_token"]
    latest = client.post(path, headers=elevated).json()["setup_token"]
    assert len({expired, replaced, latest}) == 3
    assert redeem(client, replaced).status_code == 410
    assert redeem(client, latest).status_code == 200
    authenticated = login(client, "invite_admin").json()["access_token"]
    assert client.get("/api/admin/metrics", headers={"Authorization": f"Bearer {authenticated}"}).status_code == 200
    logs = client.get("/api/admin/logs", headers=elevated, params={"target_type": "user", "target_id": user_id})
    assert sum(row["action"] == "user.setup.reissue" for row in logs.json()["operation_logs"]) == 2


def test_disabling_or_granting_admin_access_invalidates_pending_setup(client, tokens):
    ordinary, elevated = (tokens(name) for name in ("admin_demo", "super_admin_demo"))
    info = invite(client, ordinary, "invite_promoted_reader", ["ordinary_user"])
    user_id = info["user"]["id"]
    link = f"{USERS}/{user_id}/setup-link"
    status = f"{USERS}/{user_id}/status"
    assert client.patch(status, headers=ordinary, json={"active": False, "reason": "暂停开通"}).status_code == 200
    assert redeem(client, info["setup_token"]).status_code == 410
    assert client.post(link, headers=ordinary).status_code == 409
    assert client.patch(status, headers=ordinary, json={"active": True, "reason": "恢复开通"}).status_code == 200
    assert redeem(client, info["setup_token"]).status_code == 410
    renewed = client.post(link, headers=ordinary).json()["setup_token"]
    role_path = f"{USERS}/{user_id}/roles"
    assert client.patch(role_path, headers=elevated, json={"roles": ["ordinary_user", "admin"], "expected_roles": ["ordinary_user"]}).status_code == 200
    assert redeem(client, renewed).status_code == 410
    assert client.post(link, headers=ordinary).status_code == 403
    assert redeem(client, client.post(link, headers=elevated).json()["setup_token"]).status_code == 200


def test_concurrent_setup_only_consumes_one_token(client, tokens):
    ordinary = tokens("admin_demo")
    info = invite(client, ordinary, "invite_concurrent_reader", ["ordinary_user"])
    ready = Barrier(2)

    def submit():
        ready.wait(timeout=5)
        return redeem(client, info["setup_token"])

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = [future.result(timeout=10) for future in [executor.submit(submit), executor.submit(submit)]]
    assert sorted(response.status_code for response in responses) == [200, 410]
    assert login(client, "invite_concurrent_reader").status_code == 200


def test_setup_columns_migrate_legacy_accounts_without_needing_links(tmp_path, monkeypatch):
    backend = create_engine(f"sqlite:///{(tmp_path / 'legacy_setup.db').as_posix()}")
    monkeypatch.setattr(database, "engine", backend)
    try:
        with backend.begin() as connection:
            connection.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, password_hash TEXT)"))
            connection.execute(text("INSERT INTO users VALUES (8, 'legacy password hash')"))
        database.ensure_schema_compatibility()
        database.ensure_schema_compatibility()
        indexes = inspect(backend).get_indexes("users")
        assert any(index["name"] == "ix_users_setup_token_digest" and index["unique"] for index in indexes)
        with backend.connect() as connection:
            row = connection.execute(text(
                "SELECT password_hash, password_setup_pending, setup_token_digest, setup_expires_at FROM users"
            )).one()
        assert row == ("legacy password hash", 0, None, None)
    finally:
        backend.dispose()
