from sqlalchemy import select

from app.database import SessionLocal
from app.models import Course, CourseApplication, Experience, Feedback, SourceRecord, User


def demo_id(db, user):
    return db.scalar(select(User.id).where(User.username == user + "_demo"))


def test_multirole_cannot_resolve_own_or_related_feedback(client, tokens):
    admin = tokens("admin_demo")
    with SessionLocal.begin() as db:
        actor = demo_id(db, "admin")
        course = db.scalar(select(Course).where(Course.active.is_(True)))
        exp = Experience(course_id=course.id, submitter_id=actor, term="2026秋", raw_text="合成授权测试")
        db.add(exp)
        db.flush()
        a = Feedback(feedback_code="AI8-self", user_id=actor, target_type="experience",
                     target_id=exp.id, category="incorrect", description="合成反馈本人权限")
        b = Feedback(feedback_code="AI8-target", user_id=demo_id(db, "reader"), target_type="experience",
                     target_id=exp.id, category="incorrect", description="合成反馈目标权限")
        db.add_all([a, b])
        db.flush()
        cases = [a.id, b.id]
    for case in cases:
        result = client.patch(f"/api/feedback/{case}", headers=admin,
                              json={"status":"maintained", "handling_note":"合成处理理由"})
        assert result.status_code == 403
    with SessionLocal() as db:
        assert all(db.get(Feedback, case).status == "pending" for case in cases)


def test_administrator_cannot_restore_course_from_own_application(client, tokens):
    admin = tokens("admin_demo")
    with SessionLocal.begin() as db:
        row = Course(school="AI8权限测试院校", name="AI8自审恢复课程", code="AUTH-8", active=False)
        db.add(row)
        db.flush()
        db.add(CourseApplication(applicant_id=demo_id(db, "admin"), course_id=row.id, status="approved"))
        cid, version = row.id, row.version
    response = client.patch(f"/api/admin/courses/{cid}/visibility", headers=admin,
                            json={"version":version,"active":True,"reason":"恢复权限回归"})
    assert response.status_code == 403


def test_administrator_cannot_restore_source_for_own_experience(client, tokens):
    admin = tokens("admin_demo")
    with SessionLocal.begin() as db:
        course = db.scalar(select(Course).where(Course.active.is_(True)))
        exp = Experience(course_id=course.id, submitter_id=demo_id(db, "admin"), term="2026秋",
                         status="published", raw_text="合成来源本人权限")
        db.add(exp)
        db.flush()
        source = SourceRecord(source_code="AI8-own-source", title="合成私有权限回归", course_id=course.id,
                              experience_id=exp.id, status="withdrawn", permission="prohibited",
                              url="https://example.test/own-source", link_status="invalid")
        db.add(source)
        db.flush()
        sid, version = source.id, source.updated_at.isoformat()
    error = client.put(f"/api/sources/{sid}/permission", headers=admin, json={
        "permission":"full_text_allowed", "reason":"恢复测试", "confirm_reviewed":True,
        "content_excerpt":"合成内容", "expected_updated_at":version})
    assert error.status_code == 403
    error = client.put(f"/api/sources/{sid}/link-status", headers=admin, json={
        "link_status":"verified","reason":"恢复测试","expected_updated_at":version})
    assert error.status_code == 403


def test_maintenance_role_cannot_review_own_experience_candidate(client, tokens):
    from datetime import UTC, datetime, timedelta

    with SessionLocal.begin() as db:
        course = db.scalar(select(Course).where(Course.active.is_(True)))
        exp = Experience(course_id=course.id, submitter_id=demo_id(db, "admin"), term="2020秋",
                         status="published", raw_text="合成维护本人权限")
        db.add(exp)
        db.flush()
        source = SourceRecord(source_code="AI8-own-maintenance", title="合成维护权限回归", course_id=course.id,
            school=course.school, experience_id=exp.id, status="active", permission="full_text_allowed",
            content_excerpt=exp.raw_text, experience_date_reviewed=True,
            experience_date=datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1000))
        db.add(source)
        db.flush()
        sid = source.id
    headers = tokens("admin_demo")
    response = client.post(f"/api/admin/maintenance/candidates/expiry_review:{sid}/reviews",
                           headers=headers, json={"decision":"maintained","reason":"合成测试保持不变"})
    assert response.status_code == 403, response.text
