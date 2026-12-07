from sqlalchemy import create_engine, inspect, text

from app import database
from app.database import SessionLocal
from app.models import SourceRecord


PAYLOAD = {
    "title": "许可验收：矢量积示例",
    "url": "https://example.org/permission-basis-source",
    "claim_group": "许可验收",
    "permission": "abstract_allowed",
    "content_excerpt": "获准摘录介绍了矢量积复习方法。",
    "confirm_reviewed": True,
}
BASIS = {"permission_basis": "授权方允许在教学项目内保存摘要。",
         "permission_basis_url": "https://example.org/licence"}


def test_new_external_grants_need_basis_and_record_is_access_controlled(client, tokens):
    admin, reviewer, reader = (tokens(name) for name in ("admin_demo", "reviewer_demo", "reader_demo"))
    url = "/api/sources"
    assert client.post(url, headers=reviewer, json=PAYLOAD | BASIS).status_code == 403
    for extra in (
        {}, {"permission_basis": "  "}, {"permission_basis_url": BASIS["permission_basis_url"]},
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
    assert private_source["permission_record"] == record

    public = client.get(f"{url}/{source['id']}").json()
    reader_list = client.get(url, headers=reader).json()["results"]
    assert any(row["id"] == source["id"] for row in reader_list)
    for view in [public, *reader_list]:
        assert "permission_record" not in view
    assert BASIS["permission_basis"] not in client.get("/api/search", params={"q": "矢量积"}).text
    assert BASIS["permission_basis"] not in client.get("/api/credibility").text
    logged = client.get("/api/admin/logs", headers=admin,
                        params={"target_type": "source", "target_id": source["id"]}).json()["operation_logs"][0]
    assert logged["details"]["permission_record"]["basis"] == record["basis"]


def test_legacy_source_can_be_reviewed_and_new_grants_require_fresh_basis(client, tokens):
    admin, reviewer = (tokens(name) for name in ("admin_demo", "reviewer_demo"))
    with SessionLocal() as db:
        legacy = SourceRecord(source_code="PERM-LEGACY-TEST", title="旧版验收来源", status="active",
                              permission="abstract_allowed", content_excerpt="旧版获准摘要。",
                              url="https://example.org/legacy-permission")
        db.add(legacy)
        db.commit()
        source_id = legacy.id

    path = f"/api/sources/{source_id}"
    permission = f"{path}/permission"
    record = next(row for row in client.get("/api/sources", headers=reviewer).json()["results"] if row["id"] == source_id)
    assert record["permission_record"] is None
    assert client.get(path).json()["content_excerpt"] == "旧版获准摘要。"
    same = {"permission": "abstract_allowed", "reason": "核查现存历史记录", "confirm_reviewed": True}
    assert client.put(permission, headers=admin, json=same).json()["source"]["permission_record"] is None
    assert client.put(permission, headers=reviewer, json=same | BASIS).status_code == 403
    assert client.put(permission, headers=admin, json=same | {"content_excerpt": "替换成新摘要"}).status_code == 422
    backfilled = client.put(permission, headers=admin, json=same | BASIS)
    assert backfilled.status_code == 200, backfilled.text
    assert backfilled.json()["source"]["permission_record"]["basis"] == BASIS["permission_basis"]

    full = same | {"permission": "full_text_allowed", "content_excerpt": "合成案例的新授权全文"}
    assert client.put(permission, headers=admin, json=full).status_code == 422
    new_basis = {"permission_basis": "授权方已另行允许保存全文。"}
    assert client.put(permission, headers=admin, json=full | new_basis).status_code == 200
    assert client.get(path).json()["content_excerpt"] == full["content_excerpt"]

    withdrawn = client.put(permission, headers=admin, json={"permission": "prohibited", "reason": "授权已撤回"})
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["source"]["permission_record"] is None
    assert client.get(path).status_code == 404
    assert all(row["source_code"] != legacy.source_code for row in client.get("/api/credibility").json()["results"])
    logs = client.get("/api/admin/logs", headers=admin,
                      params={"target_type": "source", "target_id": source_id}).json()["operation_logs"]
    assert logs[0]["details"]["previous_permission_record"]["basis"] == new_basis["permission_basis"]
    assert logs[0]["details"]["permission_record"] is None
    assert client.put(permission, headers=admin, json=full).status_code == 422
    assert client.get(path).status_code == 404


def test_permission_columns_migrate_existing_source_table(tmp_path, monkeypatch):
    legacy_db = create_engine(f"sqlite:///{(tmp_path / 'legacy_source.db').as_posix()}")
    monkeypatch.setattr(database, "engine", legacy_db)
    try:
        with legacy_db.begin() as connection:
            connection.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
            connection.execute(text("CREATE TABLE source_records (id INTEGER PRIMARY KEY, permission VARCHAR(40))"))
            connection.execute(text("INSERT INTO source_records VALUES (8, 'abstract_allowed')"))
        database.ensure_schema_compatibility()
        database.ensure_schema_compatibility()
        columns = {column["name"] for column in inspect(legacy_db).get_columns("source_records")}
        assert columns >= {"permission_basis", "permission_basis_url", "permission_verified_by", "permission_verified_at"}
        with legacy_db.connect() as connection:
            selected = connection.execute(text("SELECT id, permission, permission_basis FROM source_records")).one()
            assert selected == (8, "abstract_allowed", None)
    finally:
        legacy_db.dispose()
