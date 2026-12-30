from dataclasses import replace
from datetime import timedelta

from sqlalchemy import event, select

from app import security
from app.database import SessionLocal
from app.models import AuthSession, User, utcnow
from app.services.account_setup import issue_setup_token
from test_ai_review import pilot


def test_logout_revokes_only_authenticated_session_and_expiry(client, tokens):
    first, second = tokens("reader_demo"), tokens("reader_demo")
    assert first != second
    assert client.get("/api/auth/me", headers=first).headers["Cache-Control"] == "private, no-store"
    with SessionLocal.begin() as db:
        digest = security._session_digest(second["Authorization"].split()[1])
        assert db.get(AuthSession, digest) is not None
    assert client.post("/api/auth/logout", headers=first).status_code == 204
    assert client.get("/api/auth/me", headers=first).status_code == 401
    assert client.post("/api/qa", headers=first, json={"question":"复习课程建议"}).status_code == 401
    assert client.get("/api/auth/me", headers=second).status_code == 200
    with SessionLocal.begin() as db:
        db.get(AuthSession, digest).expires_at = utcnow() - timedelta(seconds=1)
    assert client.get("/api/auth/me", headers=second).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization":"Bearer legacy.signed"}).status_code == 401
    tokens("reader_demo")
    with SessionLocal() as db:
        assert db.get(AuthSession, digest) is None


def test_demo_shortcuts_list_four_roles_and_both_ordinary_accounts_can_sign_in(client, tokens):
    chooser = client.get("/api/auth/demo-accounts").json()
    assert chooser["local_demo_only"] is True
    assert [(entry["username"], entry["label"]) for entry in chooser["accounts"]] == [
        ("contributor_demo", "普通用户"),
        ("reviewer_demo", "审核员"),
        ("admin_demo", "管理员"),
        ("super_admin_demo", "超级管理员"),
    ]
    users = [
        client.get("/api/auth/me", headers=tokens(username)).json()
        for username in ("reader_demo", "contributor_demo")
    ]
    assert users[0]["id"] != users[1]["id"]
    assert users[0]["roles"] == users[1]["roles"] == ["ordinary_user"]


def test_imported_demo_accounts_and_links_are_rejected_in_production(client, tokens, monkeypatch):
    sessions = {name: tokens(name) for name in security.DEMO_USERNAMES}
    with SessionLocal.begin() as db:
        demo = db.scalar(select(User).where(User.username == "reader_demo"))
        link = issue_setup_token(demo)
        demo_id = demo.id
    with monkeypatch.context() as context:
        context.setattr(security, "settings", replace(security.settings, app_env="production", seed_demo_data=False))
        assert client.get("/api/auth/demo-accounts").json()["accounts"] == []
        for name, bearer in sessions.items():
            assert client.get("/api/auth/me", headers=bearer).status_code == 401
            assert client.post("/api/auth/login", json={"username":name, "password":"demo123!"}).status_code == 401
        body = {"token":link,"password":"synthetic phase5 long password"}
        assert client.post("/api/auth/reset-password", json=body).status_code == 410
        with SessionLocal.begin() as db:
            db.get(User, demo_id).password_setup_pending = True
        try:
            assert client.post("/api/auth/setup-password", json=body).status_code == 410
        finally:
            with SessionLocal.begin() as db:
                db.get(User, demo_id).password_setup_pending = False
    assert client.get("/api/auth/me", headers=sessions["reader_demo"]).status_code == 200


def test_guest_and_effective_roles_have_distinct_endpoint_access(client, tokens):
    for route in ("/api/dashboard","/api/courses","/api/search","/api/credibility"):
        assert client.get(route).status_code == 200
    roles = [None, "reader_demo", "contributor_demo", "reviewer_demo", "admin_demo", "super_admin_demo"]
    scopes = {
        "/api/answers": [401,200,200,200,200,200],
        "/api/feedback": [401,200,200,200,200,200],
        "/api/experiences/mine": [401,200,200,403,403,403],
        "/api/review/queue": [401,403,403,200,200,200],
        "/api/admin/users": [401,403,403,403,200,200],
    }
    for i, role in enumerate(roles):
        headers = tokens(role) if role else {}
        for route, statuses in scopes.items():
            assert client.get(route, headers=headers).status_code == statuses[i], (role,route)


def test_last_real_legacy_admin_excludes_unusable_accounts(pilot, monkeypatch):
    client, sessions, _ = pilot
    with sessions.begin() as db:
        encrypted = security.hash_password("synthetic phase5 long password")
        admin = User(username="phase5_legacy_admin", display_name="phase5", password_hash=encrypted,
                     roles=["admin"], active=True)
        pending = User(username="phase5_pending_admin", display_name="pending", password_hash=encrypted,
                       roles=["admin"], active=True, password_setup_pending=True)
        db.add_all([admin,pending])
        db.flush()
        target_id, pending_id = admin.id, pending.id
    monkeypatch.setattr(security, "settings", replace(security.settings, seed_demo_data=False))
    with sessions() as db:
        assert security.last_usable_administrator(db, db.get(User, target_id))
    response = client.post("/api/auth/login", json={"username":"phase5_legacy_admin",
                                                   "password":"synthetic phase5 long password"})
    assert response.status_code == 200
    bearer = {"Authorization":"Bearer "+response.json()["access_token"]}
    assert client.get("/api/admin/users",headers=bearer).status_code == 200
    assert client.patch(f"/api/admin/users/{target_id}/status", headers=bearer,
                        json={"active":False,"reason":"synthetic self-deactivation"}).status_code == 403
    with sessions.begin() as db:
        db.get(User,pending_id).password_setup_pending = False
        db.flush()
        assert not security.last_usable_administrator(db, db.get(User,target_id))
        db.get(User,pending_id).active = False
        db.get(User,target_id).active = False


def test_login_session_rolls_back_if_write_fails(client):
    import pytest

    def fail(db, *_):
        if any(isinstance(row,AuthSession) for row in db.new):
            raise RuntimeError("session rollback fixture")

    with SessionLocal() as db:
        existing = set(db.scalars(select(AuthSession.token_digest)))
    event.listen(SessionLocal,"before_flush",fail)
    try:
        with pytest.raises(RuntimeError,match="session rollback fixture"):
            client.post("/api/auth/login",json={"username":"reader_demo","password":"demo123!"})
    finally:
        event.remove(SessionLocal,"before_flush",fail)
    with SessionLocal() as db:
        assert set(db.scalars(select(AuthSession.token_digest))) == existing


def test_malformed_stored_roles_block_existing_sessions_and_role_edits(client, tokens):
    bearer = tokens("reader_demo")
    admin = tokens("super_admin_demo")
    target_id = client.get("/api/auth/me", headers=bearer).json()["id"]
    with SessionLocal.begin() as db:
        db.get(User, target_id).roles = ["admin", {"unexpected": "value"}]
    try:
        assert client.get("/api/auth/me", headers=bearer).status_code == 401
        assert client.post("/api/auth/login", json={
            "username": "reader_demo", "password": "demo123!",
        }).status_code == 401
        assert client.patch(f"/api/admin/users/{target_id}/roles", headers=admin, json={
            "roles": ["ordinary_user"], "expected_roles": [],
        }).status_code == 409
    finally:
        with SessionLocal.begin() as db:
            db.get(User, target_id).roles = ["ordinary_user"]
    assert client.get("/api/auth/me", headers=bearer).json()["roles"] == ["ordinary_user"]
