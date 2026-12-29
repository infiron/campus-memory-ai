from datetime import timedelta

from sqlalchemy import create_engine, inspect, select, text

from app import database
from app.database import SessionLocal
from app.models import AnswerRecord, Course, Experience, SourceRecord, User, utcnow


METRICS = "/api/admin/metrics"


def test_answer_vote_is_private_and_can_be_changed(client, tokens):
    reader, reviewer, admin = (tokens(name) for name in ("reader_demo", "reviewer_demo", "admin_demo"))
    question = {"question": "量子拓扑专业复习中需要准备哪些超弦实验？"}
    guest = client.post("/api/qa", json=question).json()
    assert guest["can_vote"] is False
    assert client.put(f"/api/answers/{guest['answer_id']}/vote", headers=reader,
                      json={"vote": "helpful"}).status_code == 404

    answer = client.post("/api/qa", headers=reader, json=question).json()
    assert answer["can_vote"] is True
    path = f"/api/answers/{answer['answer_id']}/vote"
    saved = client.get(f"/api/answers/{answer['answer_id']}", headers=reader).json()
    assert client.put(path, json={"vote": "helpful"}).status_code == 401
    assert client.put(path, headers=reviewer, json={"vote": "helpful"}).status_code == 404
    assert client.put(path, headers=admin, json={"vote": "helpful"}).status_code == 404
    assert client.put(path, headers=reader, json={"vote": "other"}).status_code == 422
    assert client.get(METRICS, headers=reader).status_code == 403

    before = client.get(METRICS, headers=admin).json()["answer_votes"]
    for _ in range(2):
        changed = client.put(path, headers=reader, json={"vote": "helpful"})
        assert changed.json() == {"vote": "helpful"}
    voted = client.get(METRICS, headers=admin).json()["answer_votes"]
    assert voted == before | {"helpful": before["helpful"] + 1, "unrated": before["unrated"] - 1}
    changed = client.put(path, headers=reader, json={"vote": "unhelpful"})
    assert changed.json() == {"vote": "unhelpful"}
    voted = client.get(METRICS, headers=admin).json()["answer_votes"]
    assert voted == before | {"unhelpful": before["unhelpful"] + 1, "unrated": before["unrated"] - 1}
    assert client.get(f"/api/answers/{answer['answer_id']}", headers=reader).json() == saved


def test_knowledge_gap_scope_window_and_feedback_categories(client, tokens):
    reader, admin = (tokens(name) for name in ("reader_demo", "admin_demo"))
    course_name = "知识缺口验收课程"
    with SessionLocal() as db:
        course = Course(school="验收学校", name=course_name, code="GAP-TEST")
        db.add(course)
        db.flush()
        course_id = course.id
        db.commit()

    metrics_before = client.get(METRICS, headers=admin).json()
    question = "这项验收用于查找全新的课程复习材料"
    body = {"question": question, "course_id": course_id, "term": "2026秋"}
    gap = client.post("/api/qa", headers=reader, json=body).json()
    assert gap["sufficiency"] == "insufficient"
    blocked = client.post("/api/qa", headers=reader, json=body | {"question": "能查看私人群聊天内容吗？"}).json()
    assert blocked["sufficiency"] == "insufficient"
    alternate = client.post("/api/qa", headers=reader, json=body | {"term": "不得显示的任意文本"}).json()
    assert alternate["sufficiency"] == "insufficient"
    feedback = client.post("/api/feedback", headers=reader, json={
        "category": "incorrect", "description": "这是验收测试中的反馈描述", "target_type": "answer",
        "target_id": gap["answer_id"],
    })
    assert feedback.status_code == 200, feedback.text
    with SessionLocal() as db:
        db.add_all([
            AnswerRecord(question="验收题目 31 天前", answer_text="", course_id=course_id, term="2026秋",
                         sufficiency="insufficient", evidence_gap=True, created_at=utcnow() - timedelta(days=31),
                         helpfulness="unhelpful"),
            AnswerRecord(question="验收旧记录", answer_text="", sufficiency="insufficient"),
        ])
        db.commit()

    response = client.get(METRICS, headers=admin)
    assert response.status_code == 200, response.text
    metrics = response.json()
    grouped = {row["term"]: row["count"] for row in metrics["knowledge_gaps"] if row["course_name"] == course_name}
    assert grouped == {"2026秋": 1, None: 1}
    baseline_legacy = next((row["count"] for row in metrics_before["knowledge_gaps"]
                            if not row["course_name"] and not row["term"]), 0)
    legacy = next(row["count"] for row in metrics["knowledge_gaps"] if not row["course_name"] and not row["term"])
    assert legacy == baseline_legacy + 1
    counts_before = {row["category"]: row["count"] for row in metrics_before["feedback_by_category"]}
    counts = {row["category"]: row["count"] for row in metrics["feedback_by_category"]}
    assert counts == counts_before | {"incorrect": counts_before.get("incorrect", 0) + 1}
    assert metrics["answer_votes"]["unhelpful"] == metrics_before["answer_votes"]["unhelpful"]
    for text_value in (question, "不得显示的任意文本", "这是验收测试中的反馈描述", "验收旧记录", "reader_demo"):
        assert text_value not in response.text


def test_admin_counts_use_public_source_eligibility_and_active_courses(client, tokens):
    admin = tokens("admin_demo")
    before = client.get(METRICS, headers=admin).json()
    public_before = client.get("/api/dashboard").json()
    with SessionLocal() as db:
        author_id = db.scalar(select(User.id).where(User.username == "contributor_demo"))
        active = Course(school="统计验收学校", name="统计验收启用课程", code="STATS-ON")
        disabled = Course(school=active.school, name="统计验收停用课程", code="STATS-OFF", active=False)
        db.add_all([active, disabled])
        db.flush()
        published, queued, hidden, withdrawn = [
            Experience(course_id=course.id, submitter_id=author_id, term="2026秋", raw_text="聚合统计用体验",
                       status=status)
            for course, status in [(active, "published"), (active, "pending_review"),
                                   (disabled, "published"), (active, "withdrawn")]
        ]
        db.add_all([published, queued, hidden, withdrawn])
        db.flush()
        valid = SourceRecord(source_code="STATS-VALID", title="验收来源", course_id=active.id,
                             experience_id=published.id, permission="full_text_allowed", status="active",
                             content_excerpt="有效证据")
        db.add(valid)
        db.flush()
        candidates = [
            {"experience_id": hidden.id, "course_id": disabled.id},
            {"experience_id": withdrawn.id},
            {"duplicate_of_id": valid.id},
            {"url": "https://example.invalid", "link_status": "invalid"},
            {"permission": "prohibited"},
            {"permission": "link_only"},
        ]
        for index, extra in enumerate(candidates):
            defaults = {"source_code": f"STATS-EXCLUDED-{index}", "title": "验收排除来源", "status": "active",
                        "course_id": active.id, "permission": "full_text_allowed", "content_excerpt": "测试证据"}
            db.add(SourceRecord(**(defaults | extra)))
        queued_id, valid_id = queued.id, valid.id
        db.commit()

    after = client.get(METRICS, headers=admin).json()
    public = client.get("/api/dashboard").json()
    assert after["published_experiences"] == before["published_experiences"] + 1
    assert public["published_experiences"] == public_before["published_experiences"] + 1
    assert after["pending_review"] == before["pending_review"] + 1
    assert after["active_permitted_sources"] == before["active_permitted_sources"] + 1
    assert public["active_sources"] == public_before["active_sources"] + 1
    assert "pending_review" not in public and "my_pending_submissions" not in public
    contributor = tokens("contributor_demo")
    owner = client.get("/api/dashboard", headers=contributor)
    queue = client.get("/api/review/queue", headers=admin).json()
    staff = client.get("/api/dashboard", headers=admin).json()
    assert owner.headers["Cache-Control"] == "private, no-store"
    assert "pending_review" not in owner.json()
    assert staff["pending_review"] == queue["queue_total"]
    assert client.get("/api/dashboard", headers={"Authorization": "Bearer invalid"}).status_code == 401

    with SessionLocal.begin() as db:
        db.get(Experience, queued_id).confirmed = True
        db.get(SourceRecord, valid_id).permission = "prohibited"
    after = client.get("/api/dashboard", headers=contributor).json()
    assert after["my_pending_submissions"] == owner.json()["my_pending_submissions"] + 1
    assert client.get("/api/dashboard", headers=tokens("reader_demo")).json()["my_pending_submissions"] == 0
    assert after["published_experiences"] == public["published_experiences"] - 1
    assert after["active_sources"] == public["active_sources"] - 1


def test_answer_schema_upgrade_preserves_legacy_rows(tmp_path, monkeypatch):
    legacy_db = create_engine(f"sqlite:///{(tmp_path / 'legacy.db').as_posix()}")
    monkeypatch.setattr(database, "engine", legacy_db)
    try:
        with legacy_db.begin() as connection:
            connection.execute(text("CREATE TABLE answer_records (id INTEGER PRIMARY KEY, question TEXT)"))
            connection.execute(text("INSERT INTO answer_records VALUES (7, 'legacy answer question')"))
        database.ensure_schema_compatibility()
        database.ensure_schema_compatibility()
        columns = {column["name"] for column in inspect(legacy_db).get_columns("answer_records")}
        assert columns >= {"course_id", "term", "evidence_gap", "helpfulness", "deleted_at"}
        with legacy_db.connect() as connection:
            assert connection.execute(text(
                "SELECT id, question, course_id, term, evidence_gap, helpfulness, deleted_at FROM answer_records"
            )).one() == (
                7, "legacy answer question", None, None, None, None, None
            )
    finally:
        legacy_db.dispose()
