import pytest
from sqlalchemy import create_engine, inspect, select, text

from app import database
from app.database import SessionLocal
from app.models import Course, Experience, SourcePermissionEvidence, SourceRecord, User

from conftest import SYNTHETIC_PROOF


PAYLOAD = {
    "title": "许可验收：矢量积示例",
    "url": "https://example.org/permission-basis-source",
    "claim_group": "许可验收",
    "permission": "abstract_allowed",
    "content_excerpt": "获准摘录介绍了矢量积复习方法。",
    "confirm_reviewed": True,
}
BASIS = {**SYNTHETIC_PROOF, "permission_basis": "授权方允许在教学项目内保存摘要。",
         "permission_basis_url": "https://example.org/licence"}


def test_new_external_grants_need_basis_and_record_is_access_controlled(client, tokens):
    admin, reviewer, reader = (tokens(name) for name in ("admin_demo", "reviewer_demo", "reader_demo"))
    url = "/api/sources"
    assert client.post(url, headers=reviewer, json=PAYLOAD | BASIS).status_code == 403
    for extra in (
        {}, {"permission_basis": "  "}, {"permission_basis_url": BASIS["permission_basis_url"]},
        BASIS | {"permission_grantor": ""}, BASIS | {"permission_usage": ""},
        BASIS | {"permission_reference": "", "permission_basis_url": ""},
        BASIS | {"permission_basis_url": "javascript:alert(1)"},
        BASIS | {"permission_basis": "请联系私人的许可邮箱 person@example.org"},
    ):
        response = client.post(url, headers=admin, json=PAYLOAD | extra)
        assert response.status_code == 422, response.text
    assert not any(source["title"] == PAYLOAD["title"] for source in client.get(url, headers=admin).json()["results"])

    created = client.post(url, headers=admin, json=PAYLOAD | BASIS)
    assert created.status_code == 200, created.text
    source = created.json()["source"]
    record = source["permission_record"]
    assert record["basis"] == BASIS["permission_basis"]
    assert record["url"] == BASIS["permission_basis_url"]
    assert record["verified_at"] and record["verifier_name"]
    admin_id = client.get("/api/auth/me", headers=admin).json()["id"]
    assert record["verified_by"] == admin_id
    private_source = next(row for row in client.get(url, headers=reviewer).json()["results"] if row["id"] == source["id"])
    assert "permission_record" not in private_source
    assert record["grantor"] == BASIS["permission_grantor"]
    assert record["usage"] == BASIS["permission_usage"]
    assert record["reference"] == BASIS["permission_reference"]
    assert record["locator"] == PAYLOAD["url"]
    assert record["evidence_id"]

    public = client.get(f"{url}/{source['id']}").json()
    reader_list = client.get(url, headers=reader).json()["results"]
    assert any(row["id"] == source["id"] for row in reader_list)
    for view in [public, *reader_list]:
        assert "permission_record" not in view
    assert BASIS["permission_basis"] not in client.get("/api/search", params={"q": "矢量积"}).text
    assert BASIS["permission_basis"] not in client.get("/api/credibility").text
    logged = client.get("/api/admin/logs", headers=admin,
                        params={"target_type": "source", "target_id": source["id"]}).json()["operation_logs"][0]
    assert logged["details"]["permission_record"]["evidence_id"] == record["evidence_id"]
    assert BASIS["permission_basis"] not in str(logged["details"])
    assert BASIS["permission_reference"] not in str(logged["details"])


def test_legacy_source_can_be_reviewed_and_new_grants_require_fresh_basis(client, tokens):
    admin, reviewer = (tokens(name) for name in ("admin_demo", "reviewer_demo"))
    with SessionLocal() as db:
        legacy = SourceRecord(source_code="PERM-LEGACY-TEST", title="旧版验收来源", status="active",
                              permission="abstract_allowed", content_excerpt="旧版获准摘要。",
                              url="https://example.org/legacy-permission",
                              permission_basis="原有的旧版核查说明")
        db.add(legacy)
        db.commit()
        source_id = legacy.id

    path = f"/api/sources/{source_id}"
    permission = f"{path}/permission"
    record = next(row for row in client.get("/api/sources", headers=reviewer).json()["results"] if row["id"] == source_id)
    assert "permission_record" not in record
    admin_row = client.get(path + "/registry", headers=admin).json()
    assert admin_row["permission_review_required"]
    assert admin_row["permission_record"]["evidence_id"] is None
    assert admin_row["permission_record"]["basis"] == "原有的旧版核查说明"
    assert client.get(path).json()["content_excerpt"] == "旧版获准摘要。"
    same = {"permission": "abstract_allowed", "reason": "核查现存历史记录", "confirm_reviewed": True}
    same_state = client.put(permission, headers=admin, json=same).json()["source"]
    assert same_state["permission_review_required"]
    assert same_state["permission_record"]["basis"] == admin_row["permission_record"]["basis"]
    assert client.put(permission, headers=reviewer, json=same | BASIS).status_code == 403
    assert client.put(permission, headers=admin, json=same | {"content_excerpt": "替换成新摘要"}).status_code == 422
    backfilled = client.put(permission, headers=admin, json=same | BASIS)
    assert backfilled.status_code == 200, backfilled.text
    assert backfilled.json()["source"]["permission_record"]["basis"] == BASIS["permission_basis"]
    audit = client.get("/api/admin/logs", headers=admin,
                       params={"target_type": "source", "target_id": source_id}).json()["operation_logs"][0]
    previous_id = audit["details"]["previous_permission_record"]["evidence_id"]
    archived = client.get(f"{path}/permission-evidence/{previous_id}", headers=admin).json()
    assert archived["legacy"] and archived["basis"] == "原有的旧版核查说明"

    full = same | {"permission": "full_text_allowed", "content_excerpt": "合成案例的新授权全文"}
    assert client.put(permission, headers=admin, json=full).status_code == 422
    new_basis = SYNTHETIC_PROOF | {"permission_basis": "授权方已另行允许保存全文。"}
    assert client.put(permission, headers=admin, json=full | new_basis).status_code == 200
    assert client.get(path).json()["content_excerpt"] == full["content_excerpt"]

    withdrawn = client.put(permission, headers=admin, json={"permission": "prohibited", "reason": "授权已撤回"})
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["source"]["permission_record"] is None
    assert client.get(path).status_code == 404
    assert all(row["source_code"] != legacy.source_code for row in client.get("/api/credibility").json()["results"])
    logs = client.get("/api/admin/logs", headers=admin,
                      params={"target_type": "source", "target_id": source_id}).json()["operation_logs"]
    revoked_proof = logs[0]["details"]["previous_permission_record"]["evidence_id"]
    assert logs[0]["details"]["permission_record"] is None
    assert logs[0]["details"]["old_source_status"] == "active"
    assert logs[0]["details"]["new_source_status"] == "withdrawn"
    with SessionLocal() as db:
        assert db.get(SourcePermissionEvidence, revoked_proof).permission == "full_text_allowed"
    assert client.put(permission, headers=admin, json=full).status_code == 422
    assert client.get(path).status_code == 404


def test_link_restoration_reuse_and_replacement_are_audited(client, tokens):
    admin = tokens("admin_demo")
    created = client.post("/api/sources", headers=admin, json=PAYLOAD | BASIS).json()["source"]
    path = f"/api/sources/{created['id']}"
    url = path + "/link-status"
    status = {"link_status": "verified", "reason": "重新核查链接范围和许可。"}

    def invalidate():
        invalid = client.put(url, headers=admin, json=status | {"link_status": "invalid"}).json()["source"]
        return {"expected_updated_at": invalid["updated_at"], "course_name": invalid["course_name"],
                "confirm_reviewed": True, "basis_action": "reuse"}

    review = invalidate()
    assert client.put(url, headers=admin, json=status).status_code == 409
    assert client.put(url, headers=admin, json=status | {"link_status": "unchecked"}).status_code == 409
    for change, expected in [
        ({"confirm_reviewed": False}, 422), ({"basis_action": "replace"}, 422),
        ({"expected_updated_at": "stale"}, 409),
        ({"basis_action": "replace", "permission_basis": "私人地址 person@example.org"}, 422),
    ]:
        assert client.put(url, headers=admin, json=status | {"restoration": review | change}).status_code == expected
    assert client.get(path).status_code == 404
    assert client.put(url, headers=tokens("reviewer_demo"), json=status | {"restoration": review}).status_code == 403
    reused = client.put(url, headers=admin, json=status | {"restoration": review})
    assert reused.json()["source"]["permission_record"] == created["permission_record"]
    assert client.get(path).status_code == 200
    replace = invalidate() | SYNTHETIC_PROOF | {
        "basis_action": "replace", "permission_basis": "新的授权条款允许保留本段摘要。"
    }
    saved = client.put(url, headers=admin, json=status | {"restoration": replace}).json()["source"]
    assert saved["permission_record"]["basis"] == replace["permission_basis"]
    assert saved["permission_record"]["url"] is None
    logs = client.get("/api/admin/logs", headers=admin,
                      params={"target_type": "source", "target_id": saved["id"]}).json()["operation_logs"]
    replaced, reused = [row["details"]["restoration"] for row in logs if "restoration" in row["details"]]
    assert reused["basis_action"] == "reuse" and reused["confirm_reviewed"]
    assert replaced["previous_permission_record"] == reused["permission_record"]
    assert replaced["permission_record"]["evidence_id"] == saved["permission_record"]["evidence_id"]
    assert replaced["previous_permission_record"]["evidence_id"] != replaced["permission_record"]["evidence_id"]
    assert replace["permission_basis"] not in str(replaced)


@pytest.mark.parametrize("case", ["missing_basis", "withdrawn", "revoked", "course_disabled",
                                  "scope_mismatch", "private_excerpt", "link_only"])
def test_restoration_rechecks_current_source(client, tokens, case):
    admin = tokens("admin_demo")
    with SessionLocal() as db:
        course = Course(code=f"restore-{case}", school="测试学校", name="恢复核查", active=case != "course_disabled")
        db.add(course)
        db.flush()
        source = SourceRecord(source_code=f"restore-{case}", title="恢复核查测试", school=course.school,
                              course_id=course.id, course_name="旧名称" if case == "scope_mismatch" else course.name,
                              url=PAYLOAD["url"], link_status="invalid", status="active",
                              content_excerpt=PAYLOAD["content_excerpt"], permission="abstract_allowed")
        if case == "withdrawn":
            source.experience = Experience(course_id=course.id, term="", raw_text="下架经验", status="withdrawn",
                                           submitter_id=db.scalar(select(User.id).where(User.username == "reader_demo")))
        elif case == "revoked":
            source.status, source.permission = "withdrawn", "prohibited"
        elif case == "private_excerpt":
            source.content_excerpt = "联系 author@example.org"
        elif case == "link_only":
            source.permission, source.content_excerpt = "link_only", ""
        db.add(source)
        db.commit()
        path = f"/api/sources/{source.id}"
        review = {"confirm_reviewed": True, "expected_updated_at": source.updated_at.isoformat(),
                  "course_name": source.course_name}

    def restore(**fields):
        return client.put(path + "/link-status", headers=admin, json={
            "link_status": "verified", "reason": "管理员已复核。", "restoration": review | fields})

    if case == "link_only":
        assert restore().status_code == 200
        assert client.get(path).json()["permission"] == "link_only"
    elif case == "missing_basis":
        assert restore(basis_action="reuse").status_code == 422
        assert client.get(path).status_code == 404
        assert restore(basis_action="replace", **BASIS).status_code == 200
    else:
        assert restore(basis_action="replace", **BASIS).status_code == (422 if case == "private_excerpt" else 409)
        assert client.get(path).status_code == 404


def test_permission_columns_migrate_existing_source_table(tmp_path, monkeypatch):
    legacy_db = create_engine(f"sqlite:///{(tmp_path / 'legacy_source.db').as_posix()}")
    monkeypatch.setattr(database, "engine", legacy_db)
    try:
        with legacy_db.begin() as connection:
            connection.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
            connection.execute(text(
                "CREATE TABLE source_records (id INTEGER PRIMARY KEY, source_code VARCHAR(40) UNIQUE, "
                "created_by INTEGER, permission VARCHAR(40), permission_basis TEXT)"
            ))
            connection.execute(text("INSERT INTO source_records VALUES (8, 'LEGACY-8', NULL, 'abstract_allowed', '旧授权')"))
        SourcePermissionEvidence.__table__.create(legacy_db, checkfirst=True)
        database.ensure_schema_compatibility()
        database.ensure_schema_compatibility()
        columns = {column["name"] for column in inspect(legacy_db).get_columns("source_records")}
        assert columns >= {"permission_basis", "permission_basis_url", "permission_verified_by", "permission_verified_at",
                           "registration_request_id", "registration_request_digest"}
        assert "uq_sources_creator_registration_request" in {row["name"] for row in inspect(legacy_db).get_indexes("source_records")}
        with legacy_db.connect() as connection:
            selected = connection.execute(text(
                "SELECT id, permission, permission_basis, registration_request_id FROM source_records"
            )).one()
            assert selected == (8, "abstract_allowed", "旧授权", None)
            assert connection.scalar(select(SourcePermissionEvidence.id)) is None
    finally:
        legacy_db.dispose()
