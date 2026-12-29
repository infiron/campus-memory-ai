from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app import main
from app.database import SessionLocal
from app.models import OperationLog, SourcePermissionEvidence, SourceRecord
from app.services import retrieval

from test_permission_records import BASIS, PAYLOAD


def register(client, admin, title, **changes):
    response = client.post("/api/sources", headers=admin, json=PAYLOAD | BASIS | {"title": title} | changes)
    assert response.status_code == 200, response.text
    return response.json()["source"]


def test_source_visibility_is_current_in_registry_feedback_and_maintenance(client, tokens):
    admin, reviewer, reader = (tokens(name) for name in ("admin_demo", "reviewer_demo", "reader_demo"))
    source = register(client, admin, "受保护的合成治理来源")
    path = f"/api/sources/{source['id']}"
    registry = path + "/registry"
    report = client.post("/api/feedback", headers=reader, json={
        "target_type": "source", "target_id": source["id"], "category": "incorrect", "description": "请检查合成案例中的引用。",
    })
    assert report.status_code == 200, report.text
    context = f"/api/feedback/{report.json()['feedback_id']}/source"
    candidate = f"/api/admin/maintenance/candidates/unknown_date:{source['id']}"
    assert client.get(context, headers=reader).status_code == 403
    assert client.get(registry, headers=reader).status_code == 403
    assert client.get(context, headers=reviewer).json()["content_excerpt"] == PAYLOAD["content_excerpt"]
    assert client.get(candidate, headers=reviewer).json()["sources"][0]["content_excerpt"] == PAYLOAD["content_excerpt"]
    proof = source["permission_record"]["evidence_id"]
    assert client.get(f"{path}/permission-evidence/{proof}", headers=reviewer).status_code == 403

    invalid = client.put(path + "/link-status", headers=admin, json={
        "link_status": "invalid", "reason": "合成链接已经失效", "expected_updated_at": source["updated_at"],
    })
    assert invalid.status_code == 200, invalid.text
    assert client.get(path).status_code == 404
    search = client.get("/api/search", params={"q": source["title"]}).json()["results"]
    assert all(item["id"] != source["id"] for item in search)
    for data in (
        client.get(context, headers=reviewer).json(),
        client.get(registry, headers=reviewer).json(),
        client.get(candidate, headers=reviewer).json()["sources"][0],
        client.get(registry, headers=admin).json(),
    ):
        assert data["content_unavailable_reason"]
        assert "content_excerpt" not in data and "raw_text" not in data
        assert data["score"] is None
    assert "permission_record" not in client.get(registry, headers=reviewer).json()
    assert client.get(f"{path}/permission-evidence/{proof}", headers=admin).json()["id"] == proof


def test_source_registration_retry_is_atomic_and_scoped(client, tokens, monkeypatch):
    admin = tokens("admin_demo")
    key = str(uuid4())
    headers = admin | {"Idempotency-Key": key}
    payload = PAYLOAD | BASIS | {"title": "合成来源并发登记"}
    log = main._record_operation

    def fail_audit(db, *args, **kwargs):
        if args[1] == "source.register":
            raise SQLAlchemyError("forced synthetic audit failure")
        return log(db, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(main, "_record_operation", fail_audit)
        with pytest.raises(SQLAlchemyError, match="forced synthetic audit failure"):
            client.post("/api/sources", headers=headers, json=payload)
    with SessionLocal() as db:
        assert db.scalar(select(SourceRecord.id).where(SourceRecord.title == payload["title"])) is None

    with ThreadPoolExecutor(max_workers=2) as executor:
        replies = list(executor.map(lambda _: client.post("/api/sources", headers=headers, json=payload), range(2)))
    assert [reply.status_code for reply in replies] == [200, 200]
    ids = {reply.json()["source"]["id"] for reply in replies}
    assert len(ids) == 1
    source_id = ids.pop()
    source_code = replies[0].json()["source"]["source_code"]
    different = client.post("/api/sources", headers=headers, json=payload | {"title": "登记重试不匹配"})
    assert different.status_code == 409
    with SessionLocal() as db:
        assert len(db.scalars(select(OperationLog).where(
            OperationLog.target_type == "source", OperationLog.target_id == str(source_id),
            OperationLog.action == "source.register",
        )).all()) == 1
        assert len(db.scalars(select(SourcePermissionEvidence).where(
            SourcePermissionEvidence.source_code == source_code,
        )).all()) == 1


def test_source_permission_restore_checks_version_scope_and_course(client, tokens, monkeypatch):
    admin = tokens("admin_demo")
    course = client.get("/api/courses").json()[0]
    source = register(client, admin, "合成的许可恢复来源", course_id=course["id"])
    path = f"/api/sources/{source['id']}/permission"
    revoked = client.put(path, headers=admin, json={"permission": "prohibited", "reason": "合成许可撤回"})
    assert revoked.status_code == 200, revoked.text
    revision = revoked.json()["source"]["updated_at"]
    grant = BASIS | {
        "permission": "abstract_allowed", "reason": "重新核对合成许可", "confirm_reviewed": True,
        "content_excerpt": PAYLOAD["content_excerpt"], "expected_updated_at": revision,
    }
    assert client.put(path, headers=admin, json=grant | {"expected_updated_at": "stale"}).status_code == 409
    assert client.put(path, headers=admin, json=grant | {"expected_updated_at": None}).status_code == 409

    with SessionLocal() as db:
        item = db.get(SourceRecord, source["id"])
        item.school = "合成的错误适用范围"
        db.commit()
        grant["expected_updated_at"] = item.updated_at.isoformat()
    assert client.put(path, headers=admin, json=grant).status_code == 409
    with SessionLocal() as db:
        item = db.get(SourceRecord, source["id"])
        item.school = item.course.school
        item.course.active = False
        db.commit()
        grant["expected_updated_at"] = item.updated_at.isoformat()
    try:
        assert client.put(path, headers=admin, json=grant).status_code == 409
    finally:
        with SessionLocal() as db:
            db.get(SourceRecord, source["id"]).course.active = True
            db.commit()

    def fail_audit(*args, **kwargs):
        raise SQLAlchemyError("forced permission audit failure")

    with monkeypatch.context() as patch:
        patch.setattr(main, "_record_operation", fail_audit)
        with pytest.raises(SQLAlchemyError, match="forced permission audit failure"):
            client.put(path, headers=admin, json=grant)
    assert client.get(path.removesuffix("/permission")).status_code == 404
    with ThreadPoolExecutor(max_workers=2) as executor:
        statuses = list(executor.map(lambda _: client.put(path, headers=admin, json=grant).status_code, range(2)))
    assert sorted(statuses) == [200, 409]
    assert client.get(path.removesuffix("/permission")).json()["content_excerpt"] == grant["content_excerpt"]


def test_canonical_registration_rejects_invalid_references_without_creating_source(client, tokens):
    admin = tokens("admin_demo")
    original = register(client, admin, "合成转载原始来源", term="2026春")
    repost = register(client, admin, "合成转载记录", duplicate_of_id=original["id"], term="2026春")
    upload = PAYLOAD | BASIS | {"title": "非法转载校验", "term": "2026春"}
    assert client.get(f"/api/sources/{repost['id']}").status_code == 404
    assert client.post("/api/sources", headers=admin, json=upload | {"duplicate_of_id": 2**63}).status_code == 422
    missing = client.post("/api/sources", headers=admin, json=upload | {"duplicate_of_id": 2**63 - 1})
    assert missing.status_code == 404
    assert missing.headers["X-Validation-Field"] == "duplicate_of_id"
    assert missing.json()["detail"] == "重复来源指向的原始来源不存在"
    with SessionLocal() as db:
        db.get(SourceRecord, original["id"]).duplicate_of_id = repost["id"]
        db.commit()
    try:
        response = client.post("/api/sources", headers=admin, json=upload | {"duplicate_of_id": original["id"]})
        assert response.status_code == 422, response.text
        with SessionLocal() as db:
            assert db.scalar(select(SourceRecord.id).where(SourceRecord.title == upload["title"])) is None
    finally:
        with SessionLocal() as db:
            db.get(SourceRecord, original["id"]).duplicate_of_id = None
            db.commit()


@pytest.mark.parametrize("phase", ["before_embedding", "during_generation", "before_commit"])
def test_qa_rechecks_source_before_provider_and_before_saved_answer(client, tokens, monkeypatch, phase):
    admin, reader = tokens("admin_demo"), tokens("reader_demo")
    course = client.get("/api/courses").json()[0]
    term = "2026秋"
    phrase = "铍青罗盘"
    source = register(client, admin, f"合成撤回场景 {phase}", course_id=course["id"], term=term,
                      content_excerpt=f"使用{phrase}复习特征向量。")
    path = f"/api/sources/{source['id']}/link-status"
    assert client.put(path, headers=admin, json={"link_status": "verified", "reason": "合成链接核查"}).status_code == 200
    original_base = retrieval._query_base
    original_answer = main.answer_from_evidence
    original_lock = main.lock_catalog

    def invalidate():
        with SessionLocal() as db:
            original_lock(db)
            db.get(SourceRecord, source["id"]).link_status = "invalid"
            db.commit()

    if phase == "before_embedding":
        def read_then_invalidate(db, *, for_ai=False):
            records = original_base(db, for_ai=for_ai)
            if for_ai:
                assert any(row.id == source["id"] for row in records)
                invalidate()
            return records

        async def inspect_inputs(question, inputs):
            assert all(id_ != source["id"] for id_, _ in inputs)
            return {}

        monkeypatch.setattr(retrieval, "_query_base", read_then_invalidate)
        monkeypatch.setattr(retrieval, "semantic_similarity_map", inspect_inputs)
    elif phase == "during_generation":
        async def answer_then_invalidate(question, evidence):
            assert any(item["id"] == source["id"] for item in evidence)
            result = await original_answer(question, evidence)
            assert source["id"] in result[2]
            invalidate()
            return result

        monkeypatch.setattr(main, "answer_from_evidence", answer_then_invalidate)
    else:
        def invalidate_before_answer_lock(db):
            invalidate()
            original_lock(db)

        monkeypatch.setattr(main, "lock_catalog", invalidate_before_answer_lock)

    response = client.post("/api/qa", headers=reader, json={
        "question": f"如何用{phrase}复习特征向量？", "course_id": course["id"], "term": term,
    })
    assert response.status_code == 200, response.text
    result = response.json()
    assert all(item["id"] != source["id"] for item in result["citations"])
    history = client.get(f"/api/answers/{result['answer_id']}", headers=reader).json()
    assert all(item["source_id"] != source["id"] for item in history["citations"])
