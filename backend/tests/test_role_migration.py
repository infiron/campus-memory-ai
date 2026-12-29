from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.course_management import initialize_catalog_lock
from app.database import Base, get_db
from app.models import OperationLog, User
from app.role_migration import NORMALIZE, REVERSE, VERSION, RoleMigrationError, migrate_roles
from app.seed import seed_database
from test_account_setup import login, redeem
from test_course_management import application, course_fields
from test_experience_timeliness import create_draft


@pytest.fixture
def role_copy(client, tmp_path, monkeypatch):
    path = tmp_path / "roles.sqlite"
    isolated = create_engine(f"sqlite:///{path.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(isolated)
    with Session(isolated) as db:
        initialize_catalog_lock(db)
        seed_database(db)

    legacy_roles = {
        "reader_demo": ["reader"],
        "contributor_demo": ["reader", "contributor"],
        "reviewer_demo": ["reader", "reviewer"],
        "admin_demo": ["reader", "admin", "reviewer"],
        "super_admin_demo": ["reader", "super_admin"],
    }
    with isolated.begin() as db:
        for username, stored in legacy_roles.items():
            db.execute(update(User).where(User.username == username).values(roles=stored))

    def use_copy():
        with Session(isolated) as db:
            yield db

    monkeypatch.setitem(client.app.dependency_overrides, get_db, use_copy)
    try:
        yield path, isolated
    finally:
        isolated.dispose()


def read_roles(isolated):
    with Session(isolated) as db:
        return {name: roles for name, roles in db.execute(select(User.username, User.roles))}


def operation(isolated, action):
    with Session(isolated) as db:
        return db.scalars(select(OperationLog).where(OperationLog.action == action)).all()


def test_normalize_and_reverse_preserve_sessions_grants_and_owned_work(client, tokens, role_copy):
    path, isolated = role_copy
    viewer, contributor, reviewer, admin, super_admin = (
        tokens(username) for username in (
            "reader_demo", "contributor_demo", "reviewer_demo", "admin_demo", "super_admin_demo",
        )
    )
    identities = {
        name: client.get("/api/auth/me", headers=bearer).json()
        for name, bearer in zip(
            ("reader_demo", "contributor_demo", "reviewer_demo", "admin_demo", "super_admin_demo"),
            (viewer, contributor, reviewer, admin, super_admin), strict=True,
        )
    }
    viewer_id = identities["reader_demo"]["id"]
    with Session(isolated) as db, db.begin():
        old_log = OperationLog(
            actor_id=identities["admin_demo"]["id"], action="user.roles.update",
            target_type="user", target_id=str(viewer_id),
            details={"old_roles": ["reader"], "new_roles": ["reader", "contributor"]},
        )
        db.add(old_log)
        db.flush()
        old_log_id = old_log.id
    historical = client.get(f"/api/admin/logs?operation_id={old_log_id}", headers=admin).json()

    pending = client.post("/api/admin/users", headers=admin, json={"username": "rehearsal_pending"}).json()
    revoked = tokens("reader_demo")
    assert client.post("/api/auth/logout", headers=revoked).status_code == 204
    original = read_roles(isolated)
    existing = create_draft(client, viewer)
    assert migrate_roles(path) > 0
    assert migrate_roles(path) == 0
    canonical = read_roles(isolated)
    for name, identity in identities.items():
        assert canonical[name] == identity["roles"]
    for identity, bearer in zip(identities.values(), (viewer, contributor, reviewer, admin, super_admin), strict=True):
        assert client.get("/api/auth/me", headers=bearer).json() == identity
    assert client.get("/api/auth/me", headers=revoked).status_code == 401
    assert login(client, "rehearsal_pending").status_code == 401
    assert redeem(client, pending["setup_token"]).status_code == 200
    assert client.get("/api/experiences/mine", headers=reviewer).status_code == 403
    assert client.get("/api/admin/users", headers=reviewer).status_code == 403
    assert client.get("/api/admin/users", headers=admin).status_code == 200
    assert client.get("/api/admin/users", headers=super_admin).status_code == 200

    [normalization] = operation(isolated, NORMALIZE)
    assert normalization.actor_id is None and normalization.target_id == VERSION
    assert normalization.details["before"][str(viewer_id)] == ["reader"]
    assert normalization.details["after"][str(viewer_id)] == ["ordinary_user"]
    projection = client.get(f"/api/admin/logs?operation_id={normalization.id}", headers=admin).json()
    assert projection["operation_logs"][0]["details"] == {
        "actor_type": "system", "changed_count": normalization.details["changed_count"],
    }
    assert client.get(f"/api/admin/logs/{normalization.id}/domain-history", headers=admin).status_code == 404
    assert client.get(f"/api/admin/logs?operation_id={normalization.id}", headers=viewer).status_code == 403

    created = client.post("/api/admin/users", headers=admin, json={"username": "reversal_new_ordinary"})
    assert created.status_code == 201
    assert redeem(client, created.json()["setup_token"]).status_code == 200
    signed_in = login(client, "reversal_new_ordinary").json()
    owner = {"Authorization": f"Bearer {signed_in['access_token']}"}
    draft = create_draft(client, owner)
    course = application(client, owner, course_fields(code="ROLE-REHEARSAL"))

    # Real API grant and revoke operations happen after normalization and before reversal.
    def edit(identity, roles, expected):
        return client.patch(f"/api/admin/users/{identity['id']}/roles", headers=super_admin, json={
            "roles": roles, "expected_roles": expected,
        })

    assert edit(identities["reviewer_demo"], ["reviewer", "ordinary_user"], ["reviewer"]).status_code == 200
    assert edit(identities["admin_demo"], ["reviewer"], ["admin", "reviewer"]).status_code == 200
    assert edit(signed_in["user"], ["ordinary_user", "admin"], ["ordinary_user"]).status_code == 200
    assert edit(signed_in["user"], ["ordinary_user"], ["admin", "ordinary_user"]).status_code == 200
    assert read_roles(isolated)["reversal_new_ordinary"] == ["ordinary_user"]

    assert migrate_roles(path, reverse=True) > 0
    assert migrate_roles(path, reverse=True) == 0
    assert len(operation(isolated, REVERSE)) == 1
    restored = read_roles(isolated)
    for name in ("reader_demo", "contributor_demo", "super_admin_demo"):
        assert restored[name] == original[name]
    assert restored["reviewer_demo"] == ["contributor", "reader", "reviewer"]
    assert restored["admin_demo"] == ["reviewer"]
    assert restored["reversal_new_ordinary"] == ["reader"]
    assert client.get("/api/admin/users", headers=admin).status_code == 403
    assert client.get("/api/admin/users", headers=super_admin).status_code == 200
    assert client.get("/api/admin/users", headers=owner).status_code == 403
    assert client.get("/api/experiences/mine", headers=reviewer).status_code == 200
    assert client.get("/api/auth/me", headers=owner).json() == signed_in["user"]
    assert existing["id"] in {row["id"] for row in client.get("/api/experiences/mine", headers=viewer).json()["results"]}
    assert draft["id"] in {row["id"] for row in client.get("/api/experiences/mine", headers=owner).json()["results"]}
    assert course["id"] in {row["id"] for row in client.get("/api/course-applications/mine", headers=owner).json()["results"]}
    assert client.patch(f"/api/experiences/{draft['id']}", headers=owner, json={
        "raw_text": "合成测试：回退后仍可修改本人课程复习记录。",
    }).status_code == 200
    assert client.patch(f"/api/course-applications/{course['id']}", headers=viewer, json={
        "version": course["version"], "name": "不能修改他人的私人申请",
    }).status_code == 404
    assert client.get(f"/api/admin/logs?operation_id={old_log_id}", headers=super_admin).json() == historical
    with isolated.connect() as db:
        assert db.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
        assert db.exec_driver_sql("PRAGMA foreign_key_check").first() is None


@pytest.mark.parametrize("invalid", ["null", "[]", "[1]", '["reader","unknown"]', '["reader","reader"]', "invalid JSON"])
def test_exceptional_roles_block_entire_migration(role_copy, invalid):
    path, isolated = role_copy
    with isolated.begin() as db:
        db.exec_driver_sql("UPDATE users SET roles = ? WHERE username = 'super_admin_demo'", (invalid,))
        before = db.exec_driver_sql("SELECT id, roles FROM users ORDER BY id").all()
        user_id = db.exec_driver_sql("SELECT id FROM users WHERE username = 'super_admin_demo'").scalar_one()
    with pytest.raises(RoleMigrationError, match=rf"Exceptional role arrays for user IDs: {user_id}$"):
        migrate_roles(path)
    with isolated.connect() as db:
        assert db.exec_driver_sql("SELECT id, roles FROM users ORDER BY id").all() == before
    assert operation(isolated, NORMALIZE) == []


@pytest.mark.parametrize("reverse", [False, True])
def test_failed_audit_insert_rolls_back_roles_and_allows_retry(role_copy, reverse):
    path, isolated = role_copy
    if reverse:
        migrate_roles(path)
    action = REVERSE if reverse else NORMALIZE
    before = read_roles(isolated)
    with isolated.begin() as db:
        db.exec_driver_sql(f"""
            CREATE TRIGGER interrupt_roles BEFORE INSERT ON operation_logs
            WHEN NEW.action = '{action}'
            BEGIN SELECT RAISE(ABORT, 'synthetic interruption'); END
        """)
    with pytest.raises(IntegrityError, match="synthetic interruption"):
        migrate_roles(path, reverse=reverse)
    assert read_roles(isolated) == before
    assert operation(isolated, action) == []
    with isolated.begin() as db:
        db.exec_driver_sql("DROP TRIGGER interrupt_roles")
    assert migrate_roles(path, reverse=reverse) > 0
    assert len(operation(isolated, action)) == 1


def test_missing_copy_and_reversal_without_normalization_are_rejected(role_copy):
    path, isolated = role_copy
    before = read_roles(isolated)
    missing = path.with_name("missing.sqlite")
    with pytest.raises(FileNotFoundError):
        migrate_roles(missing)
    assert not missing.exists()
    with pytest.raises(RoleMigrationError, match="No completed"):
        migrate_roles(path, reverse=True)
    assert read_roles(isolated) == before



def test_parallel_normalizations_apply_once(role_copy):
    path, isolated = role_copy
    with ThreadPoolExecutor(max_workers=2) as pool:
        changed = sorted(pool.map(migrate_roles, (path, path)))
    assert changed[0] == 0 < changed[1]
    assert len(operation(isolated, NORMALIZE)) == 1


def test_foreign_key_violations_block_normalization(role_copy):
    path, isolated = role_copy
    with isolated.begin() as db:
        db.exec_driver_sql("UPDATE experiences SET submitter_id = -1 WHERE id = (SELECT MIN(id) FROM experiences)")
        assert db.exec_driver_sql("PRAGMA foreign_key_check").first() is not None
    before = read_roles(isolated)
    with pytest.raises(RoleMigrationError, match="Foreign key check failed"):
        migrate_roles(path)
    assert read_roles(isolated) == before
    assert operation(isolated, NORMALIZE) == []
