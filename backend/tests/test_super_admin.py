from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import os
from pathlib import Path
import subprocess
import sys
from threading import Barrier

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import security
from app.database import Base, SessionLocal
from app.models import SourceRecord, User
from app.security import hash_password
from app.seed import seed_database


USERS = "/api/admin/users"
SUPER_DEMO = "super_admin_demo"


def create_user(username, *, active=True):
    with SessionLocal() as db:
        user = User(username=username, display_name=username, password_hash=hash_password("demo123!"),
                    roles=["reader"], active=active)
        db.add(user)
        db.commit()
        return user.id


def role_rows(client, headers):
    response = client.get(USERS, headers=headers)
    assert response.status_code == 200, response.text
    return {user["username"]: user for user in response.json()["results"]}


def test_super_admin_inherits_admin_access_and_controls_admin_grants(client, tokens):
    ordinary, elevated, reviewer = (tokens(name) for name in ("admin_demo", SUPER_DEMO, "reviewer_demo"))
    username = "super_admin_grant_test"
    target_id = create_user(username)
    inactive_id = create_user("disabled_role_status_test", active=False)
    existing_token = tokens(username)
    routes = ["/api/admin/metrics", "/api/admin/logs", "/api/admin/scoring-config",
              "/api/admin/courses", "/api/course-applications/queue?stage=pending_admin", "/api/sources"]
    for path in routes:
        response = client.get(path, headers=elevated)
        assert response.status_code == 200, (path, response.text)

    users = role_rows(client, elevated)
    assert users[SUPER_DEMO]["roles"] == ["super_admin"]
    assert users["disabled_role_status_test"]["id"] == inactive_id
    assert users["disabled_role_status_test"]["active"] is False
    assert "admin" in users[username]["editable_roles"]
    assert "admin" not in role_rows(client, ordinary)[username]["editable_roles"]
    assert "admin" not in users[SUPER_DEMO]["editable_roles"]
    assert "super_admin" not in users[SUPER_DEMO]["editable_roles"]

    target = f"{USERS}/{target_id}/roles"
    ordinary_roles = ["ordinary_user"]
    assert client.patch(target, headers=elevated, json={"roles": ["reader"], "expected_roles": ["reader"]}).status_code == 409
    assert client.patch(target, headers=elevated, json={"roles": ordinary_roles}).status_code == 409
    assert client.patch(target, headers=reviewer, json={"roles": ["reviewer"], "expected_roles": ordinary_roles}).status_code == 403
    assert client.patch(target, headers=ordinary, json={"roles": ["admin"], "expected_roles": ordinary_roles}).status_code == 403
    assert client.patch(f"{USERS}/{users['admin_demo']['id']}/roles", headers=ordinary,
                        json={"roles": ["reviewer"], "expected_roles": ["admin", "reviewer"]}).status_code == 403
    assert client.patch(target, headers=elevated, json={"roles": ["super_admin"], "expected_roles": ordinary_roles}).status_code == 403
    assert client.patch(f"{USERS}/{users[SUPER_DEMO]['id']}/roles", headers=elevated,
                        json={"roles": ordinary_roles, "expected_roles": ["super_admin"]}).status_code == 403
    assert client.patch(target, headers=elevated, json={"roles": []}).status_code == 422
    assert client.patch(target, headers=elevated, json={"roles": ["not-a-role"]}).status_code == 422

    assigned = client.patch(target, headers=ordinary, json={"roles": ["reviewer"], "expected_roles": ordinary_roles})
    assert assigned.json()["roles"] == ["reviewer"]
    assert client.get("/api/experiences/mine", headers=existing_token).status_code == 403
    assert client.get("/api/admin/metrics", headers=existing_token).status_code == 403
    granted = client.patch(target, headers=elevated, json={"roles": ["admin", "ordinary_user"],
                                                           "expected_roles": assigned.json()["roles"]})
    assert granted.status_code == 200, granted.text
    assert client.get("/api/experiences/mine", headers=existing_token).status_code == 200
    with SessionLocal() as db:
        assert db.get(User, target_id).roles == ["admin", "contributor", "reader"]
    assert client.get("/api/admin/metrics", headers=existing_token).status_code == 200
    assert client.patch(target, headers=ordinary, json={"roles": ordinary_roles,
                        "expected_roles": granted.json()["roles"]}).status_code == 403
    removed = client.patch(target, headers=elevated, json={"roles": ordinary_roles,
                                                           "expected_roles": granted.json()["roles"]})
    assert removed.status_code == 200, removed.text
    assert client.get("/api/admin/metrics", headers=existing_token).status_code == 403
    assert client.get("/api/auth/me", headers=existing_token).json()["roles"] == ordinary_roles
    logs = client.get("/api/admin/logs", headers=elevated, params={"target_type": "user", "target_id": target_id})
    rows = logs.json()["operation_logs"]
    assert [row["action"] for row in rows] == ["user.roles.update"] * 3
    assert rows[0]["actor_id"] == users[SUPER_DEMO]["id"]
    assert rows[0]["details"] == {"old_roles": granted.json()["roles"], "new_roles": removed.json()["roles"]}


def test_simultaneous_role_edits_reject_the_stale_preview(client, tokens):
    elevated = tokens(SUPER_DEMO)
    target_id = create_user("role_concurrent_test")
    path = f"{USERS}/{target_id}/roles"
    ready = Barrier(2)

    def edit(role):
        ready.wait(timeout=5)
        return client.patch(path, headers=elevated, json={"roles": ["ordinary_user", role], "expected_roles": ["ordinary_user"]})

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = [future.result(timeout=10) for future in [executor.submit(edit, "admin"), executor.submit(edit, "reviewer")]]
    assert sorted(response.status_code for response in results) == [200, 409]
    saved = next(response.json()["roles"] for response in results if response.status_code == 200)
    assert role_rows(client, elevated)["role_concurrent_test"]["roles"] == saved
    logs = client.get("/api/admin/logs", headers=elevated, params={"target_type": "user", "target_id": target_id})
    assert len(logs.json()["operation_logs"]) == 1


def test_demo_super_admin_cannot_sign_in_outside_demo_settings(client, tokens, monkeypatch):
    elevated = tokens(SUPER_DEMO)
    assert SUPER_DEMO in {entry["username"] for entry in client.get("/api/auth/demo-accounts").json()["accounts"]}
    monkeypatch.setattr(security, "settings", replace(security.settings, seed_demo_data=False))
    assert SUPER_DEMO not in {entry["username"] for entry in client.get("/api/auth/demo-accounts").json()["accounts"]}
    assert client.get("/api/auth/me", headers=elevated).status_code == 401
    login = client.post("/api/auth/login", json={"username": SUPER_DEMO, "password": "demo123!"})
    assert login.status_code == 401


def test_demo_upgrade_adds_a_separate_account_and_preserves_existing_roles():
    engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            db.add(User(username="admin_demo", display_name="Old admin", roles=["reader", "admin"], password_hash="test"))
            db.add(SourceRecord(source_code="M1", title="Legacy local demo marker", demo_data=True))
            db.commit()
            seed_database(db)
            seed_database(db)
            rows = dict(db.execute(select(User.username, User.roles)).all())
            assert rows == {"admin_demo": ["reader", "admin"], SUPER_DEMO: ["reader", "super_admin"]}
    finally:
        engine.dispose()


def test_bootstrap_creates_production_super_admin_without_demo_credentials(tmp_path):
    root = Path(__file__).resolve().parents[2]
    database_url = f"sqlite:///{(tmp_path / 'roles.db').as_posix()}"
    fake_initial_password = "Test-only-bootstrap-credentials"
    output = subprocess.run(
        [sys.executable, str(root / "scripts/create_admin.py"), "--super-admin"], cwd=root / "backend",
        env=os.environ | {
            "DATABASE_URL": database_url, "APP_ENV": "production", "SEED_DEMO_DATA": "false",
            "INITIAL_ADMIN_USERNAME": "deployment_owner", "INITIAL_ADMIN_NAME": "Deployment Owner",
            "INITIAL_ADMIN_PASSWORD": fake_initial_password,
        },
        capture_output=True, text=True, check=True, timeout=15,
    )
    assert "super_admin" in output.stdout
    assert fake_initial_password not in output.stdout
    engine = create_engine(database_url)
    try:
        with Session(engine) as db:
            assert db.scalar(select(User)).roles == ["reader", "reviewer", "super_admin"]
    finally:
        engine.dispose()
