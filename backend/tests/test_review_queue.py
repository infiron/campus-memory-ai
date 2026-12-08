from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, delete, inspect, select, text

from app import database, main
from app.database import SessionLocal
from app.models import Course, Experience, OperationLog, ReviewLog, SourceRecord, User


QUEUE = "/api/review/queue"
TERM = "2026秋"
FIRST = datetime(2026, 11, 1, 10, 30)


@pytest.fixture
def courses():
    with SessionLocal() as db:
        course = Course(name="审核筛选验收课程", school="审核验收学校", code="QUEUE-ON")
        other = Course(name=course.name, school="另一所学校", code="QUEUE-OTHER")
        disabled = Course(name="审核验收停用课程", school=course.school, code="QUEUE-OFF", active=False)
        db.add_all([course, other, disabled])
        db.commit()
        ids = (course.id, other.id, disabled.id)
    yield ids
    with SessionLocal() as db:
        exp_ids = list(db.scalars(select(Experience.id).where(Experience.course_id.in_(ids))))
        source_ids = list(db.scalars(select(SourceRecord.id).where(SourceRecord.course_id.in_(ids))))
        db.execute(delete(ReviewLog).where(ReviewLog.experience_id.in_(exp_ids)))
        for target_type, target_ids in (("experience", exp_ids), ("source", source_ids)):
            db.execute(delete(OperationLog).where(
                OperationLog.target_type == target_type, OperationLog.target_id.in_([str(item) for item in target_ids])
            ))
        db.execute(delete(SourceRecord).where(SourceRecord.course_id.in_(ids)))
        db.execute(delete(Experience).where(Experience.course_id.in_(ids)))
        db.execute(delete(Course).where(Course.id.in_(ids)))
        db.commit()


def test_review_queue_filters_and_orders_confirmed_submissions(client, tokens, courses):
    reviewer = tokens("reviewer_demo")
    admin = tokens("super_admin_demo")
    reader = tokens("reader_demo")
    course, other, disabled = courses
    with SessionLocal() as db:
        contributor_id = db.scalar(select(User.id).where(User.username == "contributor_demo"))

        def entry(title, **overrides):
            defaults = {
                "course_id": course, "submitter_id": contributor_id, "raw_text": title, "term": TERM,
                "status": "pending_review", "confirmed": True, "created_at": FIRST, "updated_at": FIRST,
            }
            row = Experience(**(defaults | overrides))
            db.add(row)
            return row

        legacy = entry("历史送审记录", updated_at=FIRST - timedelta(hours=1))
        records = [entry(f"已确认记录 {index}", created_at=FIRST - timedelta(days=index),
                         updated_at=FIRST + timedelta(days=index), submitted_at=FIRST + timedelta(minutes=index))
                   for index in range(32)]
        entry("同一学校但不同学期", term="2025秋")
        entry("其他学校同名课程", course_id=other)
        entry("尚未确认的记录", confirmed=False)
        entry("不属于审核队列的草稿", status="draft")
        published = entry("停用课程的历史发布", course_id=disabled, status="published")
        db.flush()
        expected = [legacy.id, *(row.id for row in records)]
        published_id = published.id
        db.commit()

    assert client.get(QUEUE).status_code == 401
    assert client.get(QUEUE, headers=reader).status_code == 403
    params = {"course_id": course, "term": f" {TERM} "}
    first = client.get(QUEUE, headers=reviewer, params=params).json()
    second = client.get(QUEUE, headers=reviewer, params=params | {"page": 2}).json()
    assert (first["page"], first["count"], first["total"], first["total_pages"], first["page_size"]) == (1, 30, 33, 2, 30)
    assert (second["page"], second["count"], second["total"]) == (2, 3, 33)
    assert [row["id"] for row in first["results"] + second["results"]] == expected
    assert first["results"][0]["submitted_at"] is None
    assert first["results"][1]["submitted_at"] == FIRST.isoformat()
    assert first["queue_total"] >= 35
    assert {item["id"] for item in first["courses"]} >= {course, other}

    exact = client.get(QUEUE, headers=reviewer, params=params | {"experience_id": expected[-1]}).json()
    assert [row["id"] for row in exact["results"]] == [expected[-1]]
    empty = client.get(QUEUE, headers=reviewer, params=params | {"experience_id": published_id, "page": 4}).json()
    assert (empty["results"], empty["page"], empty["total_pages"], empty["total"]) == ([], 1, 0, 0)
    published = client.get(QUEUE, headers=admin, params={"queue_status": "published", "course_id": disabled}).json()
    assert [row["id"] for row in published["results"]] == [published_id]
    assert next(item for item in published["courses"] if item["id"] == disabled)["active"] is False
    assert client.get(QUEUE, headers=reviewer, params={"page": 0}).status_code == 422


def test_return_resubmit_approve_and_withdraw_refresh_the_current_queue(client, tokens, courses, monkeypatch):
    contributor = tokens("contributor_demo")
    reviewer = tokens("reviewer_demo")
    course, _, _ = courses
    params = {"course_id": course, "term": TERM}
    now = FIRST
    monkeypatch.setattr(main, "utcnow", lambda: now)
    draft_ids = []
    for raw in ("原文描述课程复习时所用的示例方法。", "另一份课程作业整理经验也准备好送审。"):
        created = client.post("/api/experiences", headers=contributor, json=params | {"raw_text": raw})
        assert created.status_code == 200, created.text
        draft_ids.append(created.json()["experience"]["id"])

    def submit(draft_id, revised=None):
        body = {"difficulty": "课程学习难点已核对"}
        if revised:
            body["raw_text"] = revised
        result = client.post(f"/api/experiences/{draft_id}/confirm", headers=contributor, json=body)
        assert result.status_code == 200, result.text
        return result.json()["experience"]

    first, second = draft_ids
    assert submit(second)["submitted_at"] == FIRST.isoformat()
    now += timedelta(minutes=5)
    assert submit(first)["submitted_at"] == now.isoformat()
    queued = client.get(QUEUE, headers=reviewer, params=params | {"limit": 1, "page": 2}).json()
    assert queued["results"][0]["id"] == first

    reviewed = client.post(f"/api/experiences/{first}/review", headers=reviewer,
                           json={"action": "return", "reason": "请补充原始说明。"})
    assert reviewed.status_code == 200, reviewed.text
    remaining = client.get(QUEUE, headers=reviewer, params=params | {"limit": 1, "page": 2}).json()
    assert (remaining["page"], remaining["total"], remaining["results"][0]["id"]) == (1, 1, second)

    now += timedelta(minutes=5)
    resubmitted = submit(first, "补充修订后的原文，明确了复习的适用情形。")
    assert resubmitted["submitted_at"] == now.isoformat()
    entry = client.get(QUEUE, headers=reviewer, params=params | {"experience_id": first}).json()["results"][0]
    assert entry["raw_text"] != entry["original_raw_text"]

    published = client.post(f"/api/experiences/{first}/review", headers=reviewer,
                            json={"action": "approve", "claim_group": "核查复习经验"})
    assert published.status_code == 200, published.text
    publication_params = params | {"queue_status": "published", "experience_id": first}
    assert client.get(QUEUE, headers=reviewer, params=publication_params).json()["total"] == 1
    removed = client.post(f"/api/experiences/{first}/review", headers=reviewer,
                          json={"action": "unpublish", "reason": "核查后下架。"})
    assert removed.status_code == 200, removed.text
    assert client.get(QUEUE, headers=reviewer, params=publication_params).json()["total"] == 0


def test_submission_timestamp_migrates_as_unknown_for_legacy_rows(tmp_path, monkeypatch):
    backend = create_engine(f"sqlite:///{(tmp_path / 'legacy_queue.db').as_posix()}")
    monkeypatch.setattr(database, "engine", backend)
    try:
        with backend.begin() as connection:
            connection.execute(text(
                "CREATE TABLE experiences (id INTEGER PRIMARY KEY, submitter_id INTEGER, status TEXT)"
            ))
            connection.execute(text("INSERT INTO experiences VALUES (7, 1, 'pending_review')"))
        database.ensure_schema_compatibility()
        database.ensure_schema_compatibility()
        assert "submitted_at" in {column["name"] for column in inspect(backend).get_columns("experiences")}
        with backend.connect() as connection:
            assert connection.execute(text("SELECT id, status, submitted_at FROM experiences")).one() == (
                7, "pending_review", None,
            )
    finally:
        backend.dispose()
