import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from threading import Barrier

from fastapi import HTTPException
import pytest
from sqlalchemy import create_engine, delete, event, func, select, text
from sqlalchemy.exc import SQLAlchemyError

from app import database, main
from app.database import SessionLocal, engine
from app.models import AnswerRecord, EvidenceLink, OperationLog, SourceRecord, SystemSetting
from app.services.scoring import ACTIVE_SCORE_KEY, ARCHIVE_SCORE_PREFIX, DEFAULT_WEIGHTS

from test_claim_review import assessment, catalog_course, change_link, create_source, detail
from test_credibility_ranking import clear_ranking_records


RULE_PATH = "/api/admin/scoring-config"
CHANGED_WEIGHTS = {"A": 0.5, "S": 0.2, "T": 0.2, "D": 0.1}


@pytest.fixture
def score_rules():
    filter_ = SystemSetting.key.startswith(ACTIVE_SCORE_KEY, autoescape=True)
    with SessionLocal() as db:
        originals = [dict(row) for row in db.execute(select(SystemSetting.__table__).where(filter_)).mappings()]
    yield
    with SessionLocal() as db:
        db.execute(delete(SystemSetting).where(filter_))
        if originals:
            db.execute(SystemSetting.__table__.insert(), originals)
        db.commit()


def activate(client, headers, version, weights=CHANGED_WEIGHTS):
    return client.put(RULE_PATH, headers=headers, json=weights | {"expected_version": version, "confirmed": True})


def operation_count():
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(OperationLog).where(OperationLog.action == "scoring_config.update"))


def test_scoring_versions_validate_authorize_archive_and_reject_corruption(client, tokens, score_rules):
    admin = tokens("super_admin_demo")
    reviewer = tokens("reviewer_demo")
    current = client.get(RULE_PATH, headers=admin).json()
    version = current["version"]
    payload = CHANGED_WEIGHTS | {"expected_version": version, "confirmed": True}
    assert client.get(RULE_PATH, headers=reviewer).status_code == 403
    assert client.put(RULE_PATH, headers=reviewer, json=payload).status_code == 403
    assert client.get(RULE_PATH).status_code == 401
    assert client.get(RULE_PATH, headers=admin, params={"version": "V9999.0"}).status_code == 404
    invalid_bodies = [payload | {"A": value} for value in (-0.1, 1.01, "0.5", True, None, float("inf"))]
    invalid_bodies += [payload | {"A": 0.5002}, payload | {"confirmed": False}, CHANGED_WEIGHTS]
    for body in invalid_bodies:
        response = client.put(
            RULE_PATH, headers=admin | {"Content-Type": "application/json"}, content=json.dumps(body),
        )
        assert response.status_code == 422, response.text
    assert client.get(RULE_PATH, headers=admin).json() == current

    # Both extreme component values and the exact tolerance endpoints are valid.
    for weights in ({"A": 1, "S": 0, "T": 0, "D": 0}, {"A": 0.9999, "S": 0, "T": 0, "D": 0},
                    {"A": 1, "S": 0.0001, "T": 0, "D": 0}):
        updated = activate(client, admin, version, weights)
        assert updated.status_code == 200, updated.text
        version = updated.json()["version"]
        assert updated.json()["weights"] == weights
    archived = client.get(RULE_PATH, headers=admin, params={"version": current["version"]}).json()
    assert archived["weights"] == current["weights"] and archived["formula"] == current["formula"]
    assert current["version"] in client.get(RULE_PATH, headers=admin).json()["archived_versions"]

    with SessionLocal() as db:
        row = db.scalar(select(SystemSetting).where(SystemSetting.key == ARCHIVE_SCORE_PREFIX + current["version"]))
        row.value = {"A": 1}
        db.commit()
    assert client.get(RULE_PATH, headers=admin, params={"version": current["version"]}).status_code == 503
    assert client.get(RULE_PATH, headers=admin).json()["version"] == version
    with SessionLocal() as db:
        row = db.scalar(select(SystemSetting).where(SystemSetting.key == ACTIVE_SCORE_KEY))
        row.value = {"A": 1}
        db.commit()
    assert client.get("/api/credibility").status_code == 503


@pytest.mark.parametrize("initial", [False, True])
def test_atomic_rule_activation_handles_rollback_and_concurrent_editors(client, tokens, score_rules, initial):
    admin = tokens("admin_demo")
    if initial:
        with SessionLocal() as db:
            db.execute(delete(SystemSetting).where(SystemSetting.key.startswith(ACTIVE_SCORE_KEY, autoescape=True)))
            db.commit()
    current = client.get(RULE_PATH, headers=admin).json()
    if initial:
        assert current["version"] == "V1.0" and current["weights"] == DEFAULT_WEIGHTS
    elif current["version"] == "V1.0":
        assert activate(client, admin, current["version"], DEFAULT_WEIGHTS).status_code == 200
        current = client.get(RULE_PATH, headers=admin).json()
    count = operation_count()

    def fail_audit(_conn, _cursor, statement, *_args):
        if statement.startswith("INSERT INTO operation_logs"):
            raise HTTPException(503, "模拟审计保存失败")

    event.listen(engine, "before_cursor_execute", fail_audit)
    try:
        assert activate(client, admin, current["version"]).status_code == 503
    finally:
        event.remove(engine, "before_cursor_execute", fail_audit)
    assert client.get(RULE_PATH, headers=admin).json() == current
    assert operation_count() == count

    barrier = Barrier(2)

    def save():
        barrier.wait(timeout=5)
        return activate(client, admin, current["version"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = [pool.submit(save) for _ in range(2)]
        assert sorted(result.result(timeout=10).status_code for result in responses) == [200, 409]
    winner = next(result.result().json() for result in responses if result.result().status_code == 200)
    assert client.get(RULE_PATH, headers=admin).json()["version"] == winner["version"]
    assert client.get(RULE_PATH, headers=admin, params={"version": current["version"]}).json()["weights"] == current["weights"]
    assert operation_count() == count + 1


def test_history_replays_original_tie_after_weights_and_uncited_peer_change(client, tokens, score_rules, monkeypatch):
    owner, admin = (tokens(name) for name in ("reader_demo", "admin_demo"))
    course = catalog_course(client)
    today = datetime.now(timezone.utc).date().isoformat()
    claim = "黄铜齿轮刻度与弹簧图定位复习步骤"
    sources = [create_source(client, admin, course, f"rank-replay-{tag}", assessment(), claim_group=claim,
                             published_at=today, content_excerpt=f"{tag}版：{claim}。按顺序独立复核。")
               for tag in ("lead", "peer")]
    for source in sources:
        change_link(client, admin, source, "verified")
    lead, peer = sources
    peer_title = peer["title"]

    async def cite_lead(question, evidence):
        assert {item["id"] for item in evidence} >= {lead["id"]}
        return "先按黄铜齿轮刻度复习。[1]", "evidence-template", [lead["id"]]

    monkeypatch.setattr(main, "answer_from_evidence", cite_lead)
    scope = {"course_id": course["id"], "term": "2026春", "question": f"如何用{claim}？"}
    response = client.post("/api/qa", headers=owner, json=scope)
    assert response.status_code == 200, response.text
    fresh = response.json()
    live, = fresh["citations"]
    assert live["ranking"]["position"] == 1 and live["tied_for_first"]
    assert live["rule_version"] == fresh["scoring_rule"]["version"]
    assert live["score_reference_date"] == today
    path = f"/api/answers/{fresh['answer_id']}"
    assert client.get(path, headers=admin).status_code == 404
    with SessionLocal() as db:
        saved = db.get(AnswerRecord, fresh["answer_id"]).score_replay
        assert len(saved["groups"]) == 1 and len(saved["groups"][0]["rows"]) == 2
        assert set(saved["citations"]) == {str(lead["id"])}
        assert peer_title not in json.dumps(saved, ensure_ascii=False)
        assert all(set(row) == {"origin", "s", "d", "date", "reference_date", "major_course_change",
                                "official_fact", "verified_locator", "recognized_type"}
                   for row in saved["groups"][0]["rows"])

    changed = activate(client, admin, live["rule_version"])
    assert changed.status_code == 200, changed.text
    change_link(client, admin, peer, "invalid")
    current = detail(client, lead)
    assert current["rule_version"] == changed.json()["version"] and current["score_formula"] == changed.json()["formula"]
    assert not current["ranking"]["tied"] and not current["most_credible"]
    table = client.get("/api/credibility", params={"course_id": course["id"]}).json()
    assert table["rule_version"] == current["rule_version"] and table["formula"] == current["score_formula"]
    listing = client.get("/api/sources", headers=owner).json()["results"]
    assert {row["rule_version"] for row in listing} == {current["rule_version"]}
    listed_lead = next(row for row in listing if row["id"] == lead["id"])
    assert listed_lead["score"] == current["score"]
    new_answer = client.post("/api/qa", headers=owner, json=scope).json()
    assert new_answer["scoring_rule"]["formula"] == current["score_formula"]
    assert new_answer["citations"][0]["score"] == current["score"] != live["score"]
    historic, = client.get(path, headers=owner).json()["citations"]
    assert historic["credibility_score"] == live["score"] and historic["score_a"] == live["score_a"]
    assert historic["replay_status"] == "verified" and historic["tied_for_first"] and historic["most_credible"]
    assert historic["ranking"] == {key: val for key, val in live["ranking"].items() if key != "group"}
    assert historic["score_reference_date"].startswith(today)
    assert historic["rule_version"] == live["rule_version"] and historic["score_formula"] == fresh["scoring_rule"]["formula"]

    with SessionLocal() as db:
        answer = db.get(AnswerRecord, fresh["answer_id"])
        answer.score_replay = saved | {"calculation_version": 99}
        db.commit()
    inconsistent, = client.get(path, headers=owner).json()["citations"]
    assert inconsistent["replay_status"] == "inconsistent" and inconsistent["credibility_score"] == live["score"]
    assert "ranking" not in inconsistent
    with SessionLocal() as db:
        answer = db.get(AnswerRecord, fresh["answer_id"])
        answer.score_replay = None
        db.commit()
    legacy, = client.get(path, headers=owner).json()["citations"]
    assert legacy["replay_status"] == "missing" and legacy["credibility_score"] == live["score"]
    with SessionLocal() as db:
        answer = db.get(AnswerRecord, fresh["answer_id"])
        answer.score_replay = saved
        db.commit()

    change_link(client, admin, lead, "invalid")
    masked = client.get(path, headers=owner).json()
    assert masked["evidence_unavailable"] and masked["citations"] == []
    assert masked["answer"] == "原回答的资料或引用资格已变更，请重新提问。"
    assert set(masked) == {"answer", "citations", "evidence_unavailable", "id", "question", "created_at",
                           "course_id", "course_name", "term", "sufficiency"}
    assert client.delete(path, headers=owner).status_code == 204
    with SessionLocal() as db:
        assert db.get(AnswerRecord, fresh["answer_id"]).score_replay is None
        assert db.scalar(select(EvidenceLink.id).where(EvidenceLink.answer_id == fresh["answer_id"])) is None


def test_replay_migration_preserves_old_answer_and_is_repeatable(tmp_path, monkeypatch):
    old_engine = create_engine(f"sqlite:///{tmp_path / 'historical.db'}")
    monkeypatch.setattr(database, "engine", old_engine)
    try:
        with old_engine.begin() as connection:
            connection.execute(text("CREATE TABLE answer_records (id INTEGER PRIMARY KEY, answer_text TEXT)"))
            connection.execute(text("INSERT INTO answer_records VALUES (8, 'old answer')"))
        database.ensure_schema_compatibility()
        database.ensure_schema_compatibility()
        with old_engine.connect() as connection:
            assert connection.execute(text("SELECT id, answer_text, score_replay FROM answer_records")).one() == (
                8, "old answer", None,
            )
    finally:
        old_engine.dispose()


def test_answer_keeps_one_rule_during_generation_and_replays_conflict_suppression(
    client, tokens, score_rules, monkeypatch,
):
    owner, admin = (tokens(name) for name in ("reader_demo", "admin_demo"))
    course = catalog_course(client)
    today = datetime.now(timezone.utc).date().isoformat()
    claim = "靛紫方框辨认归纳证明中的缺项"
    sources = []
    for tag in ("alpha", "beta", "conflict"):
        source = create_source(client, admin, course, f"rank-replay-conflict-{tag}", assessment(),
                               claim_group=claim if tag != "conflict" else f"另一个主张：{claim}",
                               published_at=today, content_excerpt=f"{tag}版：{claim}。独立核对步骤。")
        change_link(client, admin, source, "verified")
        sources.append(source)
    with SessionLocal() as db:
        db.get(SourceRecord, sources[2]["id"]).unresolved_conflict = True
        db.commit()

    version = client.get(RULE_PATH, headers=admin).json()["version"]

    async def change_rule_during_generation(question, evidence):
        ids = {item["id"] for item in evidence}
        assert ids >= {source["id"] for source in sources}
        activated = await asyncio.to_thread(activate, client, admin, version)
        assert activated.status_code == 200, activated.text
        return "请核对不同来源。[1][2]", "evidence-template", [source["id"] for source in sources[:2]]

    monkeypatch.setattr(main, "answer_from_evidence", change_rule_during_generation)
    response = client.post("/api/qa", headers=owner, json={"question": f"如何用{claim}？", "course_id": course["id"]})
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["scoring_rule"]["version"] == version and answer["sufficiency"] == "conflict"
    assert client.get(RULE_PATH, headers=admin).json()["version"] != version
    assert {item["rule_version"] for item in answer["citations"]} == {version}
    for item in answer["citations"]:
        assert item["ranking"]["tied"] and item["ranking"]["badge_reason"] == "answer_conflict"
        assert not item["most_credible"]
    saved = client.get(f"/api/answers/{answer['answer_id']}", headers=owner).json()["citations"]
    assert len(saved) == 2 and all(item["replay_status"] == "verified" for item in saved)
    assert all(item["ranking"]["badge_reason"] == "answer_conflict" and not item["most_credible"] for item in saved)


def test_answer_snapshot_and_links_roll_back_together(client, tokens):
    owner = tokens("reader_demo")
    course = next(course for course in client.get("/api/courses").json() if course["name"] == "线性代数")
    question = "回归保存失败：矩阵变换的题型应如何整理笔记并练习？"

    def fail_link_write(_conn, _cursor, statement, *_args):
        if statement.startswith("INSERT INTO evidence_links"):
            raise SQLAlchemyError("synthetic citation write failure")

    event.listen(engine, "before_cursor_execute", fail_link_write)
    try:
        response = client.post("/api/qa", headers=owner, json={"question": question, "course_id": course["id"]})
    finally:
        event.remove(engine, "before_cursor_execute", fail_link_write)
    assert response.status_code == 503 and "未保存" in response.json()["detail"]
    with SessionLocal() as db:
        assert db.scalar(select(AnswerRecord.id).where(AnswerRecord.question == question)) is None
