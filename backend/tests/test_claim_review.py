from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine, select, text

from conftest import SYNTHETIC_PROOF

from app import database, main
from app.database import SessionLocal
from app.models import EvidenceLink, Experience, SourceRecord

CLAIM = "合成主张：用紫色索引标签核对证明"
TERM = "2026春"


def assessment(origin="independent", scope="term_specific", **changes):
    return {"scope": scope, "origin": origin, "basis": "已查阅合成原始材料，确认该主张及适用范围。"} | changes


def catalog_course(client):
    return next(course for course in client.get("/api/courses").json() if course["name"] == "离散数学")


def create_source(client, admin, course, tag, review=None, **changes):
    body = {
        "title": f"合成主张佐证 {tag}", "url": f"https://example.org/claim-review/{tag}",
        "course_id": course["id"], "claim_group": CLAIM, "term": TERM,
        "content_excerpt": f"合成材料 {tag}：用紫色索引标签核对证明，再分别整理不理解的步骤。",
        "permission": "abstract_allowed", "confirm_reviewed": True, "author_verified": True,
        "published_at": "2026-06-01", "has_concrete_scenario": True, "has_actionable_detail": True,
        **SYNTHETIC_PROOF, "permission_basis": "已核查合成摘要许可，用于本地验收。",
    } | changes
    if review is not None:
        body["claim_review"] = review
    response = client.post("/api/sources", headers=admin, json=body)
    assert response.status_code == 200, response.text
    return response.json()["source"]


def detail(client, source):
    response = client.get(f"/api/sources/{source['id']}")
    assert response.status_code == 200, response.text
    return response.json()


def revise_claim(client, headers, source, review, **changes):
    return client.put(f"/api/sources/{source['id']}/claim-review", headers=headers, json={
        "claim_group": source["claim_group"], "expected_updated_at": source["updated_at"], **review, **changes,
    })


def change_link(client, headers, source, state):
    response = client.put(f"/api/sources/{source['id']}/link-status", headers=headers, json={
        "link_status": state, "reason": "合成测试链接状态变化",
    })
    assert response.status_code == 200, response.text


def test_independent_origins_and_identical_copies_drive_agreement(client, tokens):
    admin = tokens("admin_demo")
    course = catalog_course(client)
    claim = CLAIM + "（合成独立组）"
    a = create_source(client, admin, course, "independent-a", assessment(), claim_group=claim)
    duplicate_url = create_source(client, admin, course, "duplicate-url", assessment(),
                                  claim_group=claim, url=a["url"])
    identical_text = create_source(client, admin, course, "identical-text", assessment(),
                                   claim_group=claim, content_excerpt=duplicate_url["content_excerpt"])
    unverified = create_source(client, admin, course, "legacy-unverified", claim_group=claim)
    explicitly_shared = create_source(client, admin, course, "explicitly-shared",
                                      assessment("shared", original_source_id=a["id"]), claim_group=claim)
    for item in (a, duplicate_url, identical_text, unverified, explicitly_shared):
        assert detail(client, item)["score_a"] == 50
        assert not detail(client, item)["most_credible"]
    b = create_source(client, admin, course, "independent-b", assessment(), claim_group=claim)
    for item in (a, duplicate_url, identical_text, b):
        change_link(client, admin, item, "verified")
    assert detail(client, a)["score_a"] == 80
    assert detail(client, b)["agreement"]["verified_origins"] == 2
    assert detail(client, a)["agreement"]["merged_origin"] is True
    assert detail(client, unverified)["score_a"] == detail(client, explicitly_shared)["score_a"] == 50
    rows = client.get("/api/credibility", params={"course_id": course["id"]}).json()["results"]
    rows_by_id = {row["source_id"]: row for row in rows}
    assert rows_by_id[a["id"]]["tied_for_first"]
    assert rows_by_id[b["id"]]["tied_for_first"]
    assert not rows_by_id[duplicate_url["id"]]["most_credible"]
    assert not rows_by_id[identical_text["id"]]["most_credible"]
    c = create_source(client, admin, course, "independent-c", assessment(), claim_group=claim)
    assert detail(client, a)["score_a"] == 100
    change_link(client, admin, c, "invalid")
    assert detail(client, a)["score_a"] == 80

    granted = client.put(f"/api/sources/{b['id']}/permission", headers=admin, json={
        "permission": "link_only", "reason": "合成许可撤回场景",
    })
    assert granted.status_code == 200, granted.text
    assert detail(client, a)["score_a"] == 50


def test_explicit_general_advice_and_exact_term_and_school_scopes(client, tokens):
    admin = tokens("admin_demo")
    course = catalog_course(client)
    claim = CLAIM + "（合成范围组）"
    a = create_source(client, admin, course, "general-a", assessment(scope="general_advice"), claim_group=claim, term="")
    b = create_source(client, admin, course, "general-b", assessment(scope="general_advice"), claim_group=claim, term="2025秋")
    unrelated = create_source(client, admin, course, "term-only", assessment(), claim_group=claim)
    unknown_term = create_source(client, admin, course, "unknown-scope", claim_group=claim, term="未知")
    cross_school = client.post("/api/admin/courses", headers=admin, json={
        "school": "合成跨校范围", "name": course["name"], "code": "TEST-SCOPE",
        "evidence_note": "合成课程目录资料", "reason": "隔离测试",
    })
    assert cross_school.status_code == 201, cross_school.text
    other = create_source(client, admin, cross_school.json(), "cross-school-origin",
                          assessment(scope="general_advice"), claim_group=claim, term="")
    assert detail(client, a)["score_a"] == detail(client, b)["score_a"] == 80
    assert detail(client, a)["agreement"]["scope"] == "general_advice"
    assert detail(client, unrelated)["score_a"] == detail(client, other)["score_a"] == 50
    assert detail(client, unknown_term)["score"] is None
    assert detail(client, unknown_term)["limitations"]

    scoped = revise_claim(client, admin, b, assessment(scope="general_advice"), unresolved_conflict=True)
    assert scoped.status_code == 200, scoped.text
    assert detail(client, a)["score_a"] == 20
    assert not detail(client, a)["most_credible"]
    assert detail(client, unrelated)["score_a"] == 50


def test_suggestions_and_claim_review_require_permission_scope_and_freshness(client, tokens):
    admin, reviewer, reader = (tokens(name) for name in ("admin_demo", "reviewer_demo", "reader_demo"))
    course = catalog_course(client)
    claim = CLAIM + "（合成候选组）"
    original = create_source(client, admin, course, "suggestion-origin", assessment(), claim_group=claim)
    pending = create_source(client, admin, course, "suggestion-unverified", claim_group=claim)
    payload = {"source_id": pending["id"], "claim_group": claim}
    url = "/api/sources/claim-matches"
    assert client.post(url, headers=reader, json=payload).status_code == 403
    assert client.post(url, headers=reviewer, json=payload).status_code == 403
    response = client.post(url, headers=admin, json=payload)
    assert response.status_code == 200, response.text
    matched = next(item for item in response.json()["results"] if item["id"] == original["id"])
    assert matched["can_link"] and "claim_review" not in matched
    from_registration = client.post(url, headers=admin, json={
        "course_id": course["id"], "term": TERM, "claim_group": claim, "url": original["url"],
    }).json()["results"]
    assert next(item for item in from_registration if item["id"] == original["id"])["possible_same_origin"]

    assert revise_claim(client, reviewer, pending, assessment()).status_code == 403
    assert revise_claim(client, admin, pending, assessment("shared", original_source_id=pending["id"])).status_code == 422
    assert revise_claim(client, admin, pending, assessment(basis="")).status_code == 422
    assert revise_claim(client, admin, pending, assessment(basis="reviewer-note@example.org")).status_code == 422
    assert revise_claim(client, admin, pending, assessment("shared", "general_advice",
                                                           original_source_id=original["id"])).status_code == 422
    accepted = revise_claim(client, admin, pending, assessment(basis="合成内部审查依据"))
    assert accepted.status_code == 200, accepted.text
    assert revise_claim(client, admin, pending, assessment()).status_code == 409
    public = detail(client, pending)
    assert "claim_review" not in public and "合成内部审查依据" not in str(public)
    assert public["score_a"] == 80
    audit = client.get("/api/admin/logs", headers=admin, params={"target_type": "source", "target_id": pending["id"]})
    assert any(row["action"] == "source.claim_review" for row in audit.json()["operation_logs"])

    edit_content = client.put(f"/api/sources/{pending['id']}/permission", headers=admin, json={
        "permission": "abstract_allowed", "confirm_reviewed": True, "reason": "合成材料更正",
        "content_excerpt": "改正后的合成摘录，需重新独立核查。",
        **SYNTHETIC_PROOF, "permission_basis": "重新核实许可。",
    })
    assert edit_content.status_code == 200, edit_content.text
    assert detail(client, original)["score_a"] == 50


def test_missing_origin_and_official_override_require_usable_scope(client, tokens):
    admin = tokens("admin_demo")
    course = catalog_course(client)
    outside = create_source(client, admin, course, "no-defined-scope", course_id=None)
    assert detail(client, outside)["score"] is None
    no_locator = create_source(client, admin, course, "legacy-no-origin")
    with SessionLocal() as db:
        source = db.get(SourceRecord, no_locator["id"])
        source.url = ""
        db.commit()
    no_locator_score = detail(client, no_locator)
    assert no_locator_score["score"] is None
    assert "缺少可定位" in no_locator_score["limitations"][0]
    official = create_source(client, admin, course, "official", assessment(), claim_group=CLAIM + "（合成正式事实）",
                             source_type="official_document", official=True, current_official_fact=True)
    assert detail(client, official)["score_a"] == 50
    change_link(client, admin, official, "verified")
    assert detail(client, official)["score_a"] == 80
    assert detail(client, official)["agreement"]["official_fact"] is True


def test_pending_review_rollback_and_same_contributor(client, tokens, monkeypatch):
    owner, reviewer = tokens("contributor_demo"), tokens("reviewer_demo")
    course = catalog_course(client)
    claim = CLAIM + "（合成同一投稿人）"

    def prepare(suffix):
        created = client.post("/api/experiences", headers=owner, json={
            "course_id": course["id"], "term": TERM, "raw_text": f"合成投稿 {suffix}：用紫色索引标签核对每步证明。",
        })
        assert created.status_code == 200, created.text
        exp = created.json()["experience"]
        confirmed = client.post(f"/api/experiences/{exp['id']}/confirm", headers=owner, json={
            "confirm": True, "publication_authorized": True,
        })
        assert confirmed.status_code == 200, confirmed.text
        return confirmed.json()["experience"]

    def approve(exp):
        return client.post(f"/api/experiences/{exp['id']}/review", headers=reviewer, json={
            "action": "approve", "claim_group": claim, "claim_review": assessment(),
            "expected_updated_at": exp["updated_at"],
        })

    a = prepare("第一次")
    b = prepare("第二次")
    with monkeypatch.context() as scoped:
        def fail_audit(*args, **kwargs):
            raise RuntimeError("synthetic claim audit failure")
        scoped.setattr(main, "_record_operation", fail_audit)
        with pytest.raises(RuntimeError, match="synthetic claim audit failure"):
            approve(a)
    with SessionLocal() as db:
        assert db.get(Experience, a["id"]).status == "pending_review"
        assert db.scalar(select(SourceRecord).where(SourceRecord.experience_id == a["id"])) is None

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = [executor.submit(approve, a) for _ in range(2)]
        results = [outcome.result() for outcome in outcomes]
    assert sorted(result.status_code for result in results) == [200, 409]
    a_source = next(result.json()["experience"]["source_id"] for result in results if result.status_code == 200)
    suggest = client.post("/api/sources/claim-matches", headers=reviewer, json={
        "claim_group": claim, "experience_id": b["id"],
    }).json()["results"]
    assert next(item for item in suggest if item["id"] == a_source)["possible_same_origin"]
    assert approve(b).status_code == 200
    assert detail(client, {"id": a_source})["score_a"] == 50


def test_live_corroboration_does_not_rewrite_saved_answer_scores(client, tokens):
    admin, reader = tokens("admin_demo"), tokens("reader_demo")
    course = catalog_course(client)
    claim = "合成主张：用橙色分栏笔记查漏"
    first = create_source(client, admin, course, "historical-source", assessment(), claim_group=claim,
                          content_excerpt="用橙色分栏笔记核对错题中的三道步骤，逐项记下遗漏的条件。")
    change_link(client, admin, first, "verified")
    answer = client.post("/api/qa", headers=reader, json={
        "course_id": course["id"], "term": TERM, "question": "怎么用橙色分栏笔记查漏？",
    })
    assert answer.status_code == 200, answer.text
    data = answer.json()
    citation = next(item for item in data["citations"] if item["id"] == first["id"])
    assert citation["score_a"] == 50 and citation["agreement"]["verified_origins"] == 1

    create_source(client, admin, course, "new-corroboration", assessment(), claim_group=claim,
                  content_excerpt="我把橙色分栏笔记分成题目条件与推导过程，并在复习时逐栏查漏。")
    assert detail(client, first)["score_a"] == 80
    history = client.get(f"/api/answers/{data['answer_id']}", headers=reader).json()
    assert not history["evidence_unavailable"]
    with SessionLocal() as db:
        link = db.scalar(select(EvidenceLink).where(
            EvidenceLink.answer_id == data["answer_id"], EvidenceLink.source_id == first["id"]
        ))
        assert link.score_a == 50


def test_legacy_claim_review_migration_is_repeatable_and_preserves_demo_scope(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'claim_migration.db'}")
    monkeypatch.setattr(database, "engine", engine)
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE source_records (id INTEGER PRIMARY KEY, demo_data BOOLEAN, "
                              "source_code VARCHAR(40), claim_group VARCHAR(180))"))
            conn.execute(text("INSERT INTO source_records VALUES "
                              "(1, true, 'M1', 'linear-algebra-final-review'), "
                              "(2, false, 'OTHER-001', 'linear-algebra-final-review')"))
        database.ensure_schema_compatibility()
        database.ensure_schema_compatibility()
        with engine.connect() as conn:
            seeded, legacy = conn.execute(text("SELECT claim_review FROM source_records ORDER BY id")).scalars().all()
            assert '"scope": "general_advice"' in seeded
            assert legacy is None
    finally:
        engine.dispose()
