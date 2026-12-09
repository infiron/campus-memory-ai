from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text, update

from app import database, main
from app.database import SessionLocal
from app.models import EvidenceLink, Experience, OperationLog, SourceRecord, utcnow
from app.services.scoring import _timeliness


RAW = "合成测试：复习时用紫色索引标签整理概念定义和对应的练习步骤。"


def create_draft(client, owner, **fields):
    course_id = client.get("/api/courses").json()[0]["id"]
    response = client.post("/api/experiences", headers=owner, json={
        "course_id": course_id, "term": "2026秋", "raw_text": RAW, **fields,
    })
    assert response.status_code == 200, response.text
    return response.json()["experience"]


def approve(client, reviewer, draft_id, **fields):
    return client.post(f"/api/experiences/{draft_id}/review", headers=reviewer, json={
        "action": "approve", "claim_group": f"合成测试日期组 {draft_id}", **fields,
    })


def confirm(client, owner, draft_id, **fields):
    return client.post(f"/api/experiences/{draft_id}/confirm", headers=owner, json={
        "confirm": True, "publication_authorized": True, **fields,
    })


def test_date_validation_and_same_request_replay(client, tokens):
    owner = tokens("contributor_demo")
    key = owner | {"Idempotency-Key": str(uuid4())}
    course_id = client.get("/api/courses").json()[0]["id"]
    future = (utcnow().date() + timedelta(days=1)).isoformat()
    data = {"course_id": course_id, "term": "2026秋", "raw_text": RAW}
    before = len(client.get("/api/experiences/mine", headers=owner).json()["results"])
    for value in (future, "2024-02-30", "2024-02", "2024-02-29T00:00:00", 1709164800):
        rejected = client.post("/api/experiences", headers=key, json={**data, "experience_date": value})
        assert rejected.status_code == 422
    assert len(client.get("/api/experiences/mine", headers=owner).json()["results"]) == before

    draft = create_draft(client, key, experience_date="2024-02-29")
    path = f"/api/experiences/{draft['id']}"
    assert draft["experience_date"] == "2024-02-29"
    assert client.patch(path, headers=owner, json={"experience_date": future}).status_code == 422
    assert client.patch(path, headers=tokens("reader_demo"), json={"experience_date": None}).status_code == 403
    assert confirm(client, owner, draft["id"], experience_date=None).status_code == 409
    assert confirm(client, owner, draft["id"], experience_date=future).status_code == 422

    cleared = client.patch(path, headers=owner, json={"experience_date": None})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["experience"]["experience_date"] is None
    replay = client.post("/api/experiences", headers=key, json={**data, "experience_date": "2024-02-29"})
    assert replay.status_code == 200
    assert replay.json()["experience"]["id"] == draft["id"]
    assert replay.json()["experience"]["experience_date"] is None
    assert client.post("/api/experiences", headers=key, json=data).status_code == 409

    external = client.post("/api/sources", headers=tokens("admin_demo"), json={
        "title": "合成外部来源日期验证", "url": "https://example.org/occurrence-future",
        "claim_group": "合成日期测试", "experience_date": future,
    })
    assert external.status_code == 422


def test_reviewed_date_matches_live_apis_and_history_after_revision(client, tokens):
    owner, reviewer = tokens("contributor_demo"), tokens("reviewer_demo")
    occurrence = (utcnow().date() - timedelta(days=500)).isoformat()
    draft = create_draft(client, owner, experience_date=occurrence)
    draft_id = draft["id"]
    path = f"/api/experiences/{draft_id}"

    submitted = confirm(client, owner, draft_id, experience_date=occurrence)
    assert submitted.status_code == 200, submitted.text
    assert client.patch(path, headers=owner, json={"experience_date": None}).status_code == 409
    assert approve(client, reviewer, draft_id, expected_updated_at=draft["updated_at"]).status_code == 409
    reviewed = approve(client, reviewer, draft_id, expected_updated_at=submitted.json()["experience"]["updated_at"])
    assert reviewed.status_code == 200, reviewed.text
    source_id = reviewed.json()["experience"]["source_id"]

    source_path = f"/api/sources/{source_id}"
    detail = client.get(source_path).json()
    assert detail["score_t"] == 60.0
    assert detail["timeliness"]["basis"] == "experience_date"
    assert detail["timeliness"]["date"] == occurrence
    assert 13 <= detail["timeliness"]["elapsed_months"] <= 24
    score_row = next(row for row in client.get("/api/credibility").json()["results"] if row["source_id"] == source_id)
    results = client.get("/api/search", params={"course_id": draft["course_id"], "q": "紫色索引标签"}).json()["results"]
    search_result = next(row for row in results if row["id"] == source_id)
    assert score_row["timeliness"] == search_result["timeliness"] == detail["timeliness"]

    result = client.post("/api/qa", headers=owner, json={
        "question": "如何用紫色索引标签整理概念定义和对应练习步骤？",
        "course_id": draft["course_id"], "term": draft["term"],
    })
    assert result.status_code == 200, result.text
    answer = result.json()
    citation = next(c for c in answer["citations"] if c["id"] == source_id)
    history_path = f"/api/answers/{answer['answer_id']}"
    history = next(c for c in client.get(history_path, headers=owner).json()["citations"] if c["source_id"] == source_id)
    assert history["score_t"] == citation["score_t"] == detail["score_t"]
    assert history["timeliness"] == citation["timeliness"] == detail["timeliness"]

    reopened = client.post(f"{path}/revise", headers=owner)
    assert reopened.status_code == 200, reopened.text
    assert client.get(source_path).status_code == 404
    assert client.get(history_path, headers=owner).json()["evidence_unavailable"]
    assert client.patch(path, headers=owner, json={"experience_date": None}).status_code == 200
    assert confirm(client, owner, draft_id, experience_date=None).status_code == 200
    queue = client.get("/api/review/queue", headers=reviewer, params={"experience_id": draft_id}).json()
    comparison = queue["results"][0]["metadata_comparison"]
    assert comparison["baseline"] == "published"
    assert comparison["previous"]["experience_date"] == occurrence
    assert approve(client, reviewer, draft_id).status_code == 200
    detail = client.get(source_path).json()
    assert detail["experience_date"] is None and detail["score_t"] == 30.0
    assert detail["timeliness"]["basis"] == "unknown"
    assert detail["timeliness"]["elapsed_months"] is None
    with SessionLocal() as db:
        exp = db.get(Experience, draft_id)
        assert exp.original_metadata["experience_date"] == occurrence
        assert exp.published_metadata["experience_date"] is None
        saved = db.scalar(select(EvidenceLink).where(
            EvidenceLink.answer_id == answer["answer_id"], EvidenceLink.source_id == source_id
        ))
        assert saved.score_t == 60.0 and saved.timeliness["date"] == occurrence
        approval_logs = db.scalars(select(OperationLog).where(
            OperationLog.target_type == "experience", OperationLog.target_id == str(draft_id),
            OperationLog.action == "experience.approve",
        ).order_by(OperationLog.id)).all()
        assert [log.details["experience_date"] for log in approval_logs] == [occurrence, None]


def test_legacy_draft_timestamp_is_unknown_to_scoring_and_maintenance(client, tokens):
    owner, reviewer = tokens("contributor_demo"), tokens("reviewer_demo")
    draft = create_draft(client, owner)
    assert confirm(client, owner, draft["id"]).status_code == 200
    publication = approve(client, reviewer, draft["id"])
    assert publication.status_code == 200
    source_id = publication.json()["experience"]["source_id"]
    legacy_date = utcnow() - timedelta(days=900)
    with SessionLocal() as db:
        db.execute(update(SourceRecord).where(SourceRecord.id == source_id).values(
            experience_date=legacy_date, experience_date_reviewed=False, published_at=utcnow(),
        ))
        db.commit()
    detail = client.get(f"/api/sources/{source_id}").json()
    assert detail["experience_date"] is None
    assert detail["timeliness"]["basis"] == "unknown" and detail["score_t"] == 30.0
    candidates = client.get("/api/admin/maintenance/candidates", headers=reviewer).json()["results"]
    assert f"unknown_date:{source_id}" in {candidate["candidate_id"] for candidate in candidates}
    assert f"expiry_review:{source_id}" not in {candidate["candidate_id"] for candidate in candidates}

    with SessionLocal() as db:
        source = db.get(SourceRecord, source_id)
        source.experience_date_reviewed = True
        source.permission = "link_only"
        db.commit()
    link_only = client.get(f"/api/sources/{source_id}").json()
    assert link_only["experience_date"] is None and link_only["timeliness"] is None


def test_review_failure_rolls_back_date_and_concurrent_retry_publishes_once(client, tokens, monkeypatch):
    owner, reviewer = tokens("contributor_demo"), tokens("reviewer_demo")
    draft = create_draft(client, owner, experience_date=utcnow().date().isoformat())
    draft_id = draft["id"]
    assert confirm(client, owner, draft_id).status_code == 200

    def fail_audit(*args, **kwargs):
        raise RuntimeError("synthetic audit write failure")

    with monkeypatch.context() as scoped:
        scoped.setattr(main, "_record_operation", fail_audit)
        with pytest.raises(RuntimeError, match="synthetic audit write failure"):
            approve(client, reviewer, draft_id)
    with SessionLocal() as db:
        experience = db.get(Experience, draft_id)
        assert experience.status == "pending_review"
        assert experience.source is None and experience.published_metadata is None

    with ThreadPoolExecutor(max_workers=2) as executor:
        attempts = [executor.submit(approve, client, reviewer, draft_id) for _ in range(2)]
        assert sorted(attempt.result().status_code for attempt in attempts) == [200, 409]
    with SessionLocal() as db:
        experience = db.get(Experience, draft_id)
        assert experience.source.experience_date_reviewed
        assert experience.source.experience_date.date() == date.fromisoformat(draft["experience_date"])


@pytest.mark.parametrize(("occurrence", "day", "months", "expected"), [
    ("2025-01-31", "2025-02-28", 0, 100.0),
    ("2024-02-29", "2024-09-28", 6, 100.0),
    ("2024-02-29", "2024-09-29", 7, 80.0),
    ("2024-02-29", "2025-03-28", 12, 80.0),
    ("2024-02-29", "2025-03-29", 13, 60.0),
    ("2024-02-29", "2026-03-28", 24, 60.0),
    ("2024-02-29", "2026-03-29", 25, 30.0),
])
def test_timeliness_uses_completed_calendar_months(occurrence, day, months, expected):
    source = SourceRecord(experience_date=datetime.fromisoformat(occurrence), major_course_change=False)
    reference_day = datetime.fromisoformat(day)
    points, basis = _timeliness(source, reference_day)
    assert points == expected and basis["elapsed_months"] == months
    source.major_course_change = True
    points, basis = _timeliness(source, reference_day)
    assert points == 30.0 and basis["major_course_change"]

    source.experience_date = None
    source.major_course_change = False
    source.published_at = datetime.fromisoformat(occurrence)
    points, basis = _timeliness(source, reference_day)
    assert points == expected and basis["basis"] == "published_at"


def test_legacy_schema_upgrade_preserves_sources_and_saved_scores(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy_occurrence.db'}")
    monkeypatch.setattr(database, "engine", engine)
    try:
        with engine.begin() as db:
            db.execute(text("CREATE TABLE experiences (id INTEGER PRIMARY KEY, submitter_id INTEGER, raw_text TEXT)"))
            db.execute(text("INSERT INTO experiences VALUES (1, 2, 'historical text')"))
            db.execute(text("CREATE TABLE source_records (id INTEGER PRIMARY KEY, experience_id INTEGER, experience_date DATETIME)"))
            db.execute(text("INSERT INTO source_records VALUES (1, 1, '2025-10-01 08:00:00')"))
            db.execute(text("CREATE TABLE evidence_links (id INTEGER PRIMARY KEY, score_t FLOAT, score_reference_date DATETIME)"))
            db.execute(text("INSERT INTO evidence_links VALUES (1, 100, '2026-01-01 08:00:00')"))
        database.ensure_schema_compatibility()
        database.ensure_schema_compatibility()
        with engine.connect() as db:
            assert db.execute(text("SELECT raw_text, experience_date FROM experiences")).one() == ("historical text", None)
            assert db.execute(text("SELECT experience_date, experience_date_reviewed FROM source_records")).one() == (
                "2025-10-01 08:00:00", 0,
            )
            assert db.execute(text("SELECT score_t, score_reference_date, timeliness FROM evidence_links")).one() == (
                100.0, "2026-01-01 08:00:00", None,
            )
    finally:
        engine.dispose()
