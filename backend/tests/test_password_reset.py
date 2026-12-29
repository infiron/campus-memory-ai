from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from fastapi import HTTPException

from app import main
from app.database import SessionLocal
from app.models import User, utcnow
from app.security import hash_password
from app.services.account_setup import setup_token_digest


USERS = "/api/admin/users"
RESET = "/api/auth/reset-password"
SETUP = "/api/auth/setup-password"
PREVIOUS = "Old password acceptance value"
REPLACEMENT = "New password acceptance value"


def create_active_account(username, roles):
    with SessionLocal() as db:
        user = User(username=username, display_name=username, roles=roles, password_hash=hash_password(PREVIOUS))
        db.add(user)
        db.commit()
        return user.id


def sign_in(client, username, password):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def authenticated_headers(response):
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def reset_link(client, user_id, operator):
    response = client.post(f"{USERS}/{user_id}/reset-link", headers=operator)
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()["reset_token"]


def redeem(client, token, password=REPLACEMENT, *, path=RESET):
    return client.post(path, json={"token": token, "password": password})


def test_password_and_sessions_remain_valid_until_reset_is_saved(client, tokens):
    ordinary, elevated = (tokens(name) for name in ("admin_demo", "super_admin_demo"))
    username = "reset_existing_reader"
    user_id = create_active_account(username, ["reader", "contributor"])
    old_headers = authenticated_headers(sign_in(client, username, PREVIOUS))
    first_link = reset_link(client, user_id, ordinary)
    link = reset_link(client, user_id, elevated)
    assert link != first_link
    assert redeem(client, first_link).status_code == 410
    assert redeem(client, link, path=SETUP).status_code == 410
    with SessionLocal() as db:
        user = db.get(User, user_id)
        assert user.session_version == 0
        assert user.setup_token_digest == setup_token_digest(link)
        assert user.password_setup_pending is False
    assert client.get("/api/auth/me", headers=old_headers).status_code == 200
    assert sign_in(client, username, PREVIOUS).status_code == 200
    assert sign_in(client, username, REPLACEMENT).status_code == 401
    assert redeem(client, link, "short").status_code == 422
    assert client.get("/api/auth/me", headers=old_headers).status_code == 200

    changed = redeem(client, link)
    assert changed.json() == {"username": username}
    assert client.get("/api/auth/me", headers=old_headers).status_code == 401
    assert sign_in(client, username, PREVIOUS).status_code == 401
    new_headers = authenticated_headers(sign_in(client, username, REPLACEMENT))
    assert client.get("/api/auth/me", headers=new_headers).status_code == 200
    assert redeem(client, link).status_code == 410
    with SessionLocal() as db:
        user = db.get(User, user_id)
        assert user.session_version == 1
        assert user.setup_token_digest is None and user.setup_expires_at is None

    response = client.get("/api/admin/logs", headers=elevated, params={"target_type": "user", "target_id": user_id})
    assert [entry["action"] for entry in response.json()["operation_logs"]] == [
        "user.password_reset.complete", "user.password_reset.issue", "user.password_reset.issue",
    ]
    for secret in (link, first_link, PREVIOUS, REPLACEMENT):
        assert secret not in response.text


def test_password_reset_respects_account_roles_and_setup_state(client, tokens):
    ordinary, elevated, unauthorized = (tokens(name) for name in ("admin_demo", "super_admin_demo", "reviewer_demo"))
    user_id = create_active_account("reset_ordinary_admin", ["reader", "admin"])
    path = f"{USERS}/{user_id}/reset-link"
    assert client.post(path, headers=ordinary).status_code == 403
    assert client.post(path, headers=unauthorized).status_code == 403
    assert reset_link(client, user_id, elevated)
    admin_list = client.get(USERS, headers=elevated).json()["results"]
    super_id = next(row["id"] for row in admin_list if row["username"] == "super_admin_demo")
    assert client.post(f"{USERS}/{super_id}/reset-link", headers=elevated).status_code == 403

    invited = client.post(USERS, headers=ordinary, json={"username": "reset_initial_setup_only"})
    info = invited.json()
    assert client.post(f"{USERS}/{info['user']['id']}/reset-link", headers=ordinary).status_code == 409
    assert redeem(client, info["setup_token"]).status_code == 410
    assert redeem(client, info["setup_token"], path=SETUP).status_code == 200


def test_expiry_disabling_and_admin_grants_invalidate_outstanding_reset_links(client, tokens):
    ordinary, elevated = (tokens(name) for name in ("admin_demo", "super_admin_demo"))
    username = "reset_lifecycle_reader"
    user_id = create_active_account(username, ["reader"])
    token = reset_link(client, user_id, ordinary)
    with SessionLocal() as db:
        user = db.get(User, user_id)
        user.setup_expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    assert redeem(client, token).status_code == 410
    assert sign_in(client, username, PREVIOUS).status_code == 200

    fresh = reset_link(client, user_id, ordinary)
    status = f"{USERS}/{user_id}/status"
    assert client.patch(status, headers=ordinary, json={"active": False, "reason": "状态验收"}).status_code == 200
    assert client.post(f"{USERS}/{user_id}/reset-link", headers=ordinary).status_code == 409
    assert client.patch(status, headers=ordinary, json={"active": True, "reason": "恢复验收"}).status_code == 200
    assert redeem(client, fresh).status_code == 410

    pre_grant = reset_link(client, user_id, ordinary)
    assert client.patch(f"{USERS}/{user_id}/roles", headers=elevated, json={"roles": ["ordinary_user", "admin"], "expected_roles": ["ordinary_user"]}).status_code == 200
    assert redeem(client, pre_grant).status_code == 410
    assert client.post(f"{USERS}/{user_id}/reset-link", headers=ordinary).status_code == 403
    assert redeem(client, reset_link(client, user_id, elevated)).status_code == 200


def test_reset_retries_do_not_consume_the_token_if_the_transaction_fails(client, tokens, monkeypatch):
    ordinary = tokens("admin_demo")
    username = "reset_atomic_reader"
    user_id = create_active_account(username, ["reader"])
    headers = authenticated_headers(sign_in(client, username, PREVIOUS))
    token = reset_link(client, user_id, ordinary)

    def fail_audit(*_args, **_kwargs):
        raise HTTPException(status_code=503, detail="测试审计写入失败")

    with monkeypatch.context() as scoped:
        scoped.setattr(main, "_record_operation", fail_audit)
        assert redeem(client, token).status_code == 503
    assert client.get("/api/auth/me", headers=headers).status_code == 200
    assert sign_in(client, username, PREVIOUS).status_code == 200

    start = Barrier(2)

    def reset():
        start.wait(timeout=5)
        return redeem(client, token)

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = [future.result(timeout=10) for future in [executor.submit(reset), executor.submit(reset)]]
    assert sorted(response.status_code for response in responses) == [200, 410]
    assert client.get("/api/auth/me", headers=headers).status_code == 401
