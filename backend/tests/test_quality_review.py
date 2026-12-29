import pytest
from sqlalchemy import create_engine, select, text

from conftest import SYNTHETIC_PROOF

from app import database, main
from app.database import SessionLocal
from app.models import EvidenceLink, Experience

from test_claim_review import assessment, catalog_course, change_link, create_source, detail, revise_claim


PRIVATE = "内部核查记录：已对照已获准的原始材料。"


def test_external_locator_and_attribution_points_are_separate(client, tokens):
    admin = tokens("admin_demo")
    source = create_source(client, admin, catalog_course(client), "sd-verified-link",
                           author="合成作者", organization="合成机构")
    pending = detail(client, source)
    assert pending["score_s"] == pending["score_d"] == 40
    assert pending["quality_breakdown"]["traceability"]["locator"]["reason"] == "link_pending"
    assert pending["quality_breakdown"]["traceability"]["attribution"]["reason"] == "attribution_pending"

    checked = revise_claim(client, admin, source, assessment(),
                           quality_review={"attribution_basis": PRIVATE, "actionable_basis": PRIVATE})
    assert checked.status_code == 200, checked.text
    scored = detail(client, source)
    assert scored["score_s"] == 60 and scored["score_d"] == 70
    assert scored["quality_breakdown"]["completeness"]["scenario"]["points"] == 0
    assert "quality_review" not in scored and PRIVATE not in str(scored)
    change_link(client, admin, source, "verified")
    assert detail(client, source)["score_s"] == 100

    changed = client.put(f"/api/sources/{source['id']}/permission", headers=admin, json={
        "permission": "abstract_allowed", "confirm_reviewed": True,
        "reason": "合成换稿测试", "content_excerpt": "合成替换摘要，需重新核查内容。",
        **SYNTHETIC_PROOF, "permission_basis": "重新核实摘要许可。",
    })
    assert changed.status_code == 200, changed.text
    updated = detail(client, source)
    assert updated["score_d"] == 40
    assert updated["quality_breakdown"]["completeness"]["actionable"]["reason"] == "actionable_pending"
    assert updated["score_s"] == 100
    change_link(client, admin, source, "invalid")
    assert client.get(f"/api/sources/{source['id']}").status_code == 404


def test_completeness_does_not_guess_from_publication_time_or_legacy_checkboxes(client, tokens):
    admin = tokens("admin_demo")
    source = create_source(client, admin, catalog_course(client), "sd-general-advice",
                           assessment(scope="general_advice"), term="未注明学期",
                           has_concrete_scenario=True, has_actionable_detail=True)
    assert detail(client, source)["score_d"] == 20
    assert detail(client, source)["quality_breakdown"]["completeness"]["time"]["reason"] == "time_missing"


def test_review_rejects_invalid_basis_and_preserves_existing_decisions(client, tokens):
    admin, reviewer = (tokens(name) for name in ("admin_demo", "reviewer_demo"))
    source = create_source(client, admin, catalog_course(client), "sd-invalid-review", author="合成作者")
    for body in ({"scenario_basis": "短"}, {"attribution_basis": "contact@example.org"}, {"scenario_basis": True},
                 {"attribution_verified": True}):
        response = revise_claim(client, admin, source, assessment(), quality_review=body)
        assert response.status_code == 422, response.text
    denied = revise_claim(client, reviewer, source, assessment(), quality_review={"scenario_basis": PRIVATE})
    assert denied.status_code == 403
    saved = revise_claim(client, admin, source, assessment(), quality_review={"scenario_basis": PRIVATE})
    assert saved.status_code == 200, saved.text
    assert detail(client, source)["score_d"] == 70
    assert revise_claim(client, admin, source, assessment(), quality_review={}).status_code == 409


def test_internal_review_requires_confirmation_for_generic_advice_and_commits_atomically(client, tokens, monkeypatch):
    owner, reviewer = (tokens(name) for name in ("contributor_demo", "reviewer_demo"))
    course = catalog_course(client)
    for reviewed in (False, True):
        raw = "【合成】这门课较难，建议提前复习。" if not reviewed else "【合成】第四周实验遇到输入边界问题，先分别重跑两组最小数据。"
        created = client.post("/api/experiences", headers=owner, json={
            "course_id": course["id"], "term": "2026春", "raw_text": raw,
        })
        created.raise_for_status()
        exp = created.json()["experience"]
        path = f"/api/experiences/{exp['id']}"
        confirmed = client.post(path + "/confirm", headers=owner, json={
            "confirm": True, "publication_authorized": True, "difficulty": "较难", "advice": "提前复习",
        })
        confirmed.raise_for_status()
        body = {"action": "approve", "claim_group": "合成测试：复习课内任务"}
        if reviewed:
            body["quality_review"] = {"scenario_basis": "描述了第四周的实验场景。",
                                      "actionable_basis": "分别重跑两组最小数据。"}
            with monkeypatch.context() as scoped:
                def fail_audit(*args, **kwargs):
                    raise RuntimeError("synthetic quality review persistence failure")
                scoped.setattr(main, "_record_operation", fail_audit)
                with pytest.raises(RuntimeError, match="synthetic quality review"):
                    client.post(path + "/review", headers=reviewer, json=body)
            with SessionLocal() as db:
                row = db.get(Experience, exp["id"])
                assert row.status == "pending_review" and row.source is None
        response = client.post(path + "/review", headers=reviewer, json=body)
        assert response.status_code == 200, response.text
        source = detail(client, {"id": response.json()["experience"]["source_id"]})
        assert source["author"] == "匿名贡献者" and "submitter_id" not in source
        assert source["score_s"] == 100
        assert source["quality_breakdown"]["traceability"]["attribution"]["reason"] == "internal_account"
        assert source["score_d"] == (100 if reviewed else 40)


def test_answer_snapshots_keep_safe_quality_details(client, tokens):
    admin, reader = (tokens(name) for name in ("admin_demo", "reader_demo"))
    course = catalog_course(client)
    source = create_source(client, admin, course, "sd-history", author="合成作者",
                           claim_group="合成旧问答分项检查",
                           content_excerpt="用棕色索引纸签逐项检查错题中的三个前提条件。",
                           quality_review={"attribution_basis": PRIVATE, "actionable_basis": PRIVATE})
    change_link(client, admin, source, "verified")
    response = client.post("/api/qa", headers=reader, json={
        "course_id": course["id"], "term": "2026春", "question": "怎么用棕色索引纸签检查错题的前提条件？",
    })
    assert response.status_code == 200, response.text
    answer = response.json()
    citation = next(row for row in answer["citations"] if row["id"] == source["id"])
    history = client.get(f"/api/answers/{answer['answer_id']}", headers=reader).json()
    previous = next(row for row in history["citations"] if row["source_id"] == source["id"])
    assert previous["quality_breakdown"] == citation["quality_breakdown"]
    assert PRIVATE not in str(history) and PRIVATE not in str(citation)

    updated = next(row for row in client.get("/api/sources", headers=admin).json()["results"] if row["id"] == source["id"])
    assert revise_claim(client, admin, updated, assessment(), quality_review={}).status_code == 200
    assert detail(client, source)["score_d"] == 40
    with SessionLocal() as db:
        saved = db.scalar(select(EvidenceLink).where(
            EvidenceLink.answer_id == answer["answer_id"], EvidenceLink.source_id == source["id"]
        ))
        assert saved.score_d == 70
        assert saved.quality_breakdown == citation["quality_breakdown"]


def test_additive_migration_keeps_legacy_flags_pending_and_scores_intact(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'quality.db'}")
    monkeypatch.setattr(database, "engine", engine)
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE source_records (id INTEGER PRIMARY KEY, demo_data BOOLEAN, "
                              "source_code TEXT, has_actionable_detail BOOLEAN)"))
            conn.execute(text("INSERT INTO source_records VALUES (1, true, 'M2', true), (2, false, 'LEGACY', true)"))
            conn.execute(text("CREATE TABLE evidence_links (id INTEGER PRIMARY KEY, score_d FLOAT)"))
            conn.execute(text("INSERT INTO evidence_links VALUES (1, 100)"))
        database.ensure_schema_compatibility()
        database.ensure_schema_compatibility()
        with engine.connect() as conn:
            seeded, legacy = conn.execute(text("SELECT quality_review FROM source_records ORDER BY id")).scalars().all()
            assert '"reference_locator": true' in seeded
            assert legacy is None
            assert conn.execute(text("SELECT score_d, quality_breakdown FROM evidence_links")).one() == (100.0, None)
    finally:
        engine.dispose()
