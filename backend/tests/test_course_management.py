from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
import json
from uuid import uuid4

import pytest

from sqlalchemy import select

from conftest import SYNTHETIC_PROOF

from app.database import SessionLocal
from app.models import User
from app.services import ai, retrieval


@contextmanager
def add_contributor_role(username):
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == username))
        original_roles = list(user.roles)
        user.roles = [*original_roles, "contributor"]
        db.commit()
    try:
        yield
    finally:
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.username == username))
            user.roles = original_roles
            db.commit()


def course_fields(name="合成课程管理验证", school="合成课程管理学校", code="CM-101"):
    return {"school": school, "name": name, "code": code, "default_term": "2026秋", "department": "合成学院",
            "evidence_note": "核对合成课程大纲及课程名称", "reason": "验证课程管理流程"}


def application(client, user, fields):
    result = client.post("/api/course-applications", headers=user, json=fields)
    assert result.status_code == 201, result.text
    return result.json()


def submit(client, user, item):
    return client.post(f"/api/course-applications/{item['id']}/submit", headers=user,
                       json={"version": item["version"]})


def decide(client, user, item, action, **data):
    return client.post(f"/api/course-applications/{item['id']}/decision", headers=user,
                       json={"action": action, "version": item["version"], **data})


def register(client, admin, fields):
    result = client.post("/api/admin/courses", headers=admin, json=fields)
    assert result.status_code == 201, result.text
    return result.json()


def test_course_draft_creation_key_replays_once_and_preserves_owner_and_submission(client, tokens):
    from app.models import OperationLog

    owner, reviewer = (tokens(name) for name in ("contributor_demo", "reviewer_demo"))
    fields = course_fields(name="合成课程草稿重试", code="CM-RETRY")
    retry_key = str(uuid4())
    headers = owner | {"Idempotency-Key": retry_key}
    endpoint = "/api/course-applications"
    assert client.post(endpoint, json=fields).status_code == 401
    assert client.post(endpoint, headers=reviewer | {"Idempotency-Key": retry_key}, json=fields).status_code == 403
    assert client.post(endpoint, headers=owner | {"Idempotency-Key": "invalid"}, json=fields).status_code == 422

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.post(endpoint, headers=headers, json=fields), range(2)))
    assert [response.status_code for response in responses] == [201, 201]
    first, second = [response.json() for response in responses]
    assert first["id"] == second["id"] and first["status"] == "draft"
    replay = client.post(endpoint, headers=headers, json=fields | {"name": "  " + fields["name"] + "  "})
    assert replay.status_code == 201 and replay.json()["id"] == first["id"]
    assert client.post(endpoint, headers=headers, json=fields | {"reason": "不同内容"}).status_code == 409

    intentional = application(client, owner | {"Idempotency-Key": str(uuid4())}, fields)
    assert intentional["id"] != first["id"]
    with add_contributor_role("reviewer_demo"):
        separate_owner = application(client, reviewer | {"Idempotency-Key": retry_key}, fields)
        assert separate_owner["id"] != first["id"] and separate_owner["applicant_id"] != first["applicant_id"]

    assert submit(client, owner, first).status_code == 200
    assert submit(client, owner, intentional).status_code == 409
    later = client.post(endpoint, headers=headers, json=fields)
    assert later.status_code == 201
    assert later.json()["id"] == first["id"] and later.json()["status"] == "pending_review"
    with SessionLocal() as db:
        receipts = db.scalars(select(OperationLog).where(
            OperationLog.action == "course_application.create", OperationLog.target_id == str(first["id"]),
        )).all()
        assert len(receipts) == 1
        assert set(receipts[0].details) == {"request_id", "request_digest"}


def test_course_draft_retry_after_audit_transaction_failure(client, tokens):
    from sqlalchemy import event
    from sqlalchemy.orm import Session
    from fastapi import HTTPException
    from app.models import CourseApplication, OperationLog

    endpoint = "/api/course-applications"
    owner = tokens("contributor_demo")
    fields = course_fields(name="合成课程草稿回滚", code="CM-DRAFT-ROLLBACK")
    headers = owner | {"Idempotency-Key": str(uuid4())}

    def fail_create(session):
        if any(isinstance(row, OperationLog) and row.action == "course_application.create" for row in session.new):
            raise HTTPException(503, "合成事务故障")

    event.listen(Session, "before_commit", fail_create)
    try:
        assert client.post(endpoint, headers=headers, json=fields).status_code == 503
    finally:
        event.remove(Session, "before_commit", fail_create)
    with SessionLocal() as db:
        assert db.scalar(select(CourseApplication.id).where(CourseApplication.code == fields["code"])) is None
    restored = application(client, headers, fields)
    assert application(client, headers, fields)["id"] == restored["id"]
    assert application(client, owner, fields)["id"] != restored["id"]


def test_course_application_privacy_and_three_stage_flow(client, tokens):
    owner, reader, reviewer, admin = (
        tokens(name) for name in ("reader_demo", "contributor_demo", "reviewer_demo", "admin_demo")
    )
    details = course_fields()
    assert client.post("/api/course-applications", headers=reviewer, json=details).status_code == 403
    draft = application(client, owner, {})
    assert submit(client, owner, draft).status_code == 422
    url = f"/api/course-applications/{draft['id']}"
    changed = client.patch(url, headers=owner, json=details | {"version": draft["version"]}).json()
    pending = submit(client, owner, changed)
    assert pending.status_code == 200, pending.text
    assert submit(client, owner, changed).status_code == 409
    item = pending.json()
    assert item["status"] == "pending_review"
    assert all(row["name"] != details["name"] for row in client.get("/api/courses").json())
    assert client.get("/api/course-applications/queue", headers=reader).status_code == 403
    assert not any(row["id"] == item["id"] for row in client.get("/api/course-applications/mine", headers=reviewer).json()["results"])
    assert client.patch(url, json=details | {"version": item["version"]}, headers=reviewer).status_code == 403
    with add_contributor_role("reviewer_demo"):
        assert client.patch(url, json=details | {"version": item["version"]}, headers=reviewer).status_code == 404
        duplicate = application(client, reviewer, details | {"school": " " + details["school"], "code": "ｃｍ－１０１"})
        assert submit(client, reviewer, duplicate).status_code == 409

    returned = decide(client, reviewer, item, "return", reason="请补充验证说明")
    assert returned.status_code == 200, returned.text
    assert returned.json()["decision_stage"] == "review"
    revised = client.patch(url, headers=owner, json=details | {
        "version": returned.json()["version"], "evidence_url": "https://example.org/course-catalog"
    }).json()
    resumed = submit(client, owner, revised).json()
    assert resumed["status"] == "pending_review" and not resumed["decision_note"]
    assert decide(client, reviewer, resumed, "verify").status_code == 422
    verified = decide(client, reviewer, resumed, "verify", verification="人工核对公开课程目录").json()
    assert verified["status"] == "pending_admin" and not verified["course_id"]
    assert decide(client, reviewer, verified, "approve").status_code == 403
    published = decide(client, admin, verified, "approve", reason="已确认课程与所属学校")
    assert published.status_code == 200, published.text
    course_id = published.json()["course_id"]
    assert published.json()["status"] == "approved"
    assert decide(client, admin, verified, "approve").status_code == 409
    public_course = next(row for row in client.get("/api/courses").json() if row["id"] == course_id)
    assert "evidence_note" not in public_course
    logged = client.get("/api/admin/logs", headers=admin, params={
        "target_type": "course_application", "target_id": str(item["id"])
    }).json()["operation_logs"]
    assert {row["action"] for row in logged} >= {"course_application.submit", "course_application.return",
                                               "course_application.verify", "course_application.approve"}


def test_direct_approval_requires_independent_admin_and_audit_reason(client, tokens):
    admin, owner = (tokens(name) for name in ("admin_demo", "contributor_demo"))
    fields = course_fields(name="合成管理员例外甲", code="EX-001")
    with add_contributor_role("admin_demo"):
        own = submit(client, admin, application(client, admin, fields)).json()
        assert decide(client, admin, own, "direct_approve", reason="确有必要", verification="已核实").status_code == 403
    assert client.post("/api/admin/courses", headers=admin, json=fields).status_code == 409

    fields = course_fields(name="合成管理员例外乙", code="EX-002")
    item = submit(client, owner, application(client, owner, fields)).json()
    assert decide(client, admin, item, "direct_approve", verification="已核实").status_code == 422
    # A separate catalog registration can be linked when a submitted application is reviewed later.
    existing = register(client, admin, fields)
    approved = decide(client, admin, item, "direct_approve", reason="统一同一门课程",
                      verification="核对了学校、课程编号和名称", existing_course_id=existing["id"])
    assert approved.status_code == 200, approved.text
    assert approved.json()["course_id"] == existing["id"]


def test_catalog_deactivation_preserves_history_and_restores_only_eligible_content(client, tokens):
    admin, contributor, reviewer = (tokens(name) for name in ("admin_demo", "contributor_demo", "reviewer_demo"))
    details = course_fields(name="合成目录停用复核", code="VIS-001")
    course = register(client, admin, details)
    id_ = course["id"]
    path = f"/api/admin/courses/{id_}"
    assert client.post("/api/admin/courses", headers=admin, json=details | {"code": ""}).status_code == 409
    assert client.post("/api/admin/courses", headers=admin, json=details | {"school": "另一个合成学校"}).status_code == 201
    assert client.get("/api/admin/courses", headers=contributor).status_code == 403
    payload = {"course_id": id_, "term": "2026秋", "raw_text": "复习建议用琥珀色卡片整理归纳证明。"}

    def make_experience():
        result = client.post("/api/experiences", headers=contributor, json=payload)
        assert result.status_code == 200, result.text
        return f"/api/experiences/{result.json()['experience']['id']}"

    public_exp, trial, pending = (make_experience() for _ in range(3))
    for exp in (public_exp, pending):
        assert client.post(exp + "/confirm", headers=contributor, json={"confirm": True, "publication_authorized": True}).status_code == 200
    published = client.post(public_exp + "/review", headers=reviewer, json={"action": "approve", "claim_group": "归纳证明"})
    assert published.status_code == 200, published.text
    source_id = published.json()["experience"]["source_id"]
    public_url = f"/api/sources/{source_id}"
    before = client.get("/api/dashboard").json()
    question = {"question": "如何用琥珀色卡片复习归纳证明？", "course_id": id_, "term": "2026秋"}
    answer = client.post("/api/qa", headers=contributor, json=question).json()
    citation = next(row for row in answer["citations"] if row["id"] == source_id)
    report = client.post("/api/feedback", headers=contributor, json={
        "target_type": "source", "target_id": source_id, "category": "irrelevant_citation",
        "description": "合成课程引用复核", "citation": {
            "answer_id": answer["answer_id"], "evidence_link_id": citation["evidence_link_id"]},
    })
    assert report.status_code == 200, report.text
    feedback_id = report.json()["feedback_id"]

    def citation_context():
        return next(row["citation_context"] for row in client.get("/api/feedback", headers=contributor)
                    .json()["results"] if row["id"] == feedback_id)

    assert citation_context()["state"] == "current"
    aliased = client.patch(path, headers=admin, json=details | {"name":"合成目录新显示名","version":course["version"]})
    assert aliased.status_code == 200, aliased.text
    assert client.get(public_url).json()["course_name"] == "合成目录新显示名"
    course = aliased.json()
    assert client.patch(path, headers=admin, json=details | {"school": "错配学校", "version":course["version"]}).status_code == 409
    off = client.patch(path + "/visibility", headers=admin, json={"active":False,"reason":"课程目录复核","version":course["version"]})
    assert off.status_code == 200, off.text
    assert all(row["id"] != id_ for row in client.get("/api/courses").json())
    assert client.get("/api/dashboard").json()["published_experiences"] == before["published_experiences"] - 1
    assert not client.get("/api/search", params={"course_id":id_}).json()["results"]
    assert not client.get("/api/credibility", params={"course_id":id_}).json()["results"]
    assert client.get(public_url).status_code == 404
    assert client.post("/api/qa", json=question).status_code == 404
    history = client.get(f"/api/answers/{answer['answer_id']}", headers=contributor).json()
    assert history["evidence_unavailable"] and not history["citations"]
    assert citation_context()["state"] == "unavailable"
    assert "source_excerpt_span" not in citation_context()
    assert client.get(public_exp, headers=contributor).status_code == 200
    assert client.post("/api/experiences", json=payload, headers=contributor).status_code == 404
    assert client.post("/api/sources", headers=admin, json={
        "course_id": id_, "title":"合成来源","url":"https://example.org/off", "claim_group":"测试课程"
    }).status_code == 404
    assert client.post(trial + "/confirm", headers=contributor, json={}).status_code == 409
    assert client.post(pending + "/review", headers=reviewer, json={"action":"approve","claim_group":"归纳证明"}).status_code == 409

    restored = client.patch(path + "/visibility", headers=admin, json={
        "active":True, "reason":"已核查，恢复目录", "version":off.json()["version"],
    })
    assert restored.status_code == 200, restored.text
    assert citation_context()["state"] == "current"
    assert client.get(pending, headers=contributor).json()["status"] == "pending_review"
    assert client.get(public_url).status_code == 200
    assert any(row["id"] == source_id for row in client.get("/api/search", params={"course_id":id_}).json()["results"])
    filtered = client.get("/api/admin/courses", headers=admin, params={"q":"VIS-001","school":details["school"]}).json()
    assert [row["id"] for row in filtered["results"]] == [id_]
    course_logs = client.get("/api/admin/logs", headers=admin,
                             params={"target_type": "course", "target_id": id_}).json()["operation_logs"]
    assert all("reason" not in entry["details"] for entry in course_logs)
    events = client.get(f"/api/admin/courses/{id_}/history", headers=admin).json()
    assert [entry["action"] for entry in events] == ["course.create", "course.edit", "course.visibility", "course.visibility"]
    assert all(entry["actor_id"] and entry["created_at"] for entry in events)
    assert events[1]["details"]["previous"]["name"] == details["name"]
    assert events[1]["details"]["new"]["name"] == "合成目录新显示名"
    assert [(event["details"]["previous"], event["details"]["new"], event["details"]["reason"])
            for event in events[2:]] == [(True, False, "课程目录复核"), (False, True, "已核查，恢复目录")]


def test_catalog_concurrent_duplicate_registration(client, tokens):
    headers = tokens("admin_demo")
    body = course_fields(name="合成并发防重", code="CONCURRENT-001")
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.post("/api/admin/courses", headers=headers, json=body), range(2)))
    assert sorted(response.status_code for response in responses) == [201, 409]




def test_approval_rolls_back_and_concurrent_retry_creates_one_course(client, tokens):
    from fastapi import HTTPException
    from sqlalchemy import event
    from sqlalchemy.orm import Session
    from app.models import OperationLog

    owner, reviewer, admin = (tokens(name) for name in ("contributor_demo", "reviewer_demo", "admin_demo"))
    fields = course_fields(name="合成批准事务测试", code="CM-RACE")
    pending = submit(client, owner, application(client, owner, fields)).json()
    verified = decide(client, reviewer, pending, "verify", verification="已查看合成课程大纲").json()

    def fail_approval(session, *_):
        if any(isinstance(row, OperationLog) and row.action == "course_application.approve" for row in session.new):
            raise HTTPException(503, "模拟保存失败")

    event.listen(Session, "before_flush", fail_approval)
    try:
        failed = decide(client, admin, verified, "approve")
        assert failed.status_code == 503, failed.text
    finally:
        event.remove(Session, "before_flush", fail_approval)
    assert all(row["code"] != fields["code"] for row in client.get("/api/courses").json())
    stored = next(item for item in client.get("/api/course-applications/queue", headers=admin,
                                             params={"stage":"pending_admin"}).json()["results"] if item["id"] == verified["id"])
    assert stored["version"] == verified["version"] and not stored["course_id"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        decisions = list(pool.map(lambda _: decide(client, admin, verified, "approve"), range(2)))
    assert sorted(response.status_code for response in decisions) == [200, 409]
    created, = [row for row in client.get("/api/courses").json() if row["code"] == fields["code"]]
    assert created["id"] == next(response.json()["course_id"] for response in decisions if response.status_code == 200)


def test_catalog_schema_upgrade_keeps_legacy_course_id(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, text
    from app import database

    legacy = create_engine(f"sqlite:///{(tmp_path / 'legacy-courses.db').as_posix()}")
    monkeypatch.setattr(database, "engine", legacy)
    try:
        with legacy.begin() as connection:
            connection.execute(text("CREATE TABLE courses (id INTEGER PRIMARY KEY, name VARCHAR(160), active BOOLEAN)"))
            connection.execute(text("INSERT INTO courses (id, name, active) VALUES (17, 'old synthetic course', 1)"))
        database.ensure_schema_compatibility()
        database.ensure_schema_compatibility()
        with legacy.connect() as connection:
            row = connection.execute(text("SELECT id, name, active, department, evidence_url, version FROM courses")).one()
            assert tuple(row) == (17, "old synthetic course", 1, "", "", 1)
    finally:
        legacy.dispose()


def test_staff_without_ordinary_grant_cannot_apply_but_owner_can_read(client, tokens):
    reviewer = tokens("reviewer_demo")
    fields = course_fields(name="合成贡献权限验证", code="APPLICANT-ROLE")
    with add_contributor_role("reviewer_demo"):
        draft = application(client, reviewer, fields)
    url = f"/api/course-applications/{draft['id']}"

    assert client.post("/api/course-applications", json=fields).status_code == 401
    for role in ("reviewer_demo", "admin_demo", "super_admin_demo"):
        headers = tokens(role)
        assert client.post("/api/course-applications", headers=headers, json=fields).status_code == 403
        assert client.patch(url, headers=headers, json=fields | {"version": draft["version"]}).status_code == 403
        assert submit(client, headers, draft).status_code == 403

    history = client.get("/api/course-applications/mine", headers=reviewer).json()["results"]
    saved = next(row for row in history if row["id"] == draft["id"])
    assert saved["status"] == "draft" and saved["version"] == draft["version"]
    assert saved["evidence_note"] == fields["evidence_note"]
    admin_history = client.get("/api/course-applications/mine", headers=tokens("admin_demo")).json()["results"]
    assert all(row["id"] != draft["id"] for row in admin_history)


def check_matches(client, headers, fields):
    identity = {key: fields[key] for key in ("school", "name", "code")}
    return client.post("/api/course-applications/check-matches", headers=headers, json=identity)


def test_match_preview_preserves_distinct_codes_and_hides_inactive_course_details(client, tokens):
    owner, admin, reviewer = (tokens(name) for name in ("contributor_demo", "admin_demo", "reviewer_demo"))
    fields = course_fields(name="合成机器视觉专题", school="合成课程匹配学校", code="CAM-01")
    first = register(client, admin, fields)
    second = register(client, admin, fields | {"code": "CAM-02"})
    other_school = register(client, admin, fields | {"school": "其他合成学校"})
    assert check_matches(client, reviewer, fields).status_code == 403
    assert check_matches(client, None, fields).status_code == 401
    assert check_matches(client, owner, fields | {"name": " "}).status_code == 422

    normalized = fields | {"school": " 合成课程匹配学校 ", "name": "旧名称", "code": "ｃａｍ－０１"}
    exact = check_matches(client, owner, normalized).json()["courses"]
    assert [(item["id"], item["match"]) for item in exact] == [(first["id"], "same_code")]
    no_code = fields | {"code": ""}
    overlap = check_matches(client, owner, no_code).json()["courses"]
    assert {item["id"] for item in overlap} == {first["id"], second["id"]}
    assert all(item["match"] == "same_name_missing_code" for item in overlap)
    assert other_school["id"] not in {item["id"] for item in overlap}
    assert not check_matches(client, owner, fields | {"code": "CAM-03"}).json()["courses"]
    assert client.post("/api/admin/courses", headers=admin, json=no_code).status_code == 409

    disabled = client.patch(f"/api/admin/courses/{first['id']}/visibility", headers=admin,
                            json={"active": False, "reason": "合成验收停用", "version": first["version"]})
    assert disabled.status_code == 200, disabled.text
    preview = check_matches(client, owner, fields).json()
    assert preview["inactive_match"] and preview["courses"] == []
    blocked = submit(client, owner, application(client, owner, fields))
    assert blocked.status_code == 409 and fields["name"] not in blocked.json()["detail"]


def test_pending_application_preview_redacts_other_applicants_and_does_not_write(client, tokens):
    owner, reviewer = (tokens(name) for name in ("contributor_demo", "reviewer_demo"))
    fields = course_fields(name="合成盲审申请匹配", code="PRIVATE-MATCH", school="合成申请学校")
    pending = submit(client, owner, application(client, owner, fields)).json()
    preview = check_matches(client, owner, fields).json()
    assert preview["pending_match"] and preview["own_pending_codes"] == [pending["application_code"]]
    with add_contributor_role("reviewer_demo"):
        before = client.get("/api/course-applications/mine", headers=reviewer).json()
        other = check_matches(client, reviewer, fields)
        assert other.status_code == 200
        assert other.json() == {"courses": [], "inactive_match": False, "pending_match": True, "own_pending_codes": []}
        assert client.get("/api/course-applications/mine", headers=reviewer).json() == before
        duplicate = application(client, reviewer, fields)
        blocked = submit(client, reviewer, duplicate)
        assert blocked.status_code == 409 and pending["application_code"] not in blocked.text


def test_admin_links_selected_existing_course_with_verification_and_audit(client, tokens):
    owner, reviewer, admin = (tokens(name) for name in ("contributor_demo", "reviewer_demo", "admin_demo"))
    fields = course_fields(name="合成行政确认验收", code="", school="合成行政确认学校")
    draft = application(client, owner, fields)
    pending = submit(client, owner, draft)
    assert pending.status_code == 200, pending.text
    item = pending.json()
    first = register(client, admin, fields | {"code": "SEL-01"})
    second = register(client, admin, fields | {"code": "SEL-02"})
    verification, reason = "核对合成正式课程编号和课程说明", "例外情况下直接确认已有目录"
    opts = {"verification": verification, "reason": reason, "existing_course_id": second["id"]}

    queue = client.get("/api/course-applications/queue", headers=admin).json()["results"]
    entry = next(row for row in queue if row["id"] == item["id"])
    assert [course["id"] for course in entry["candidates"]] == [first["id"], second["id"]]
    assert decide(client, reviewer, item, "direct_approve", **opts).status_code == 403
    assert decide(client, admin, item, "direct_approve", **(opts | {"verification": ""})).status_code == 422
    assert decide(client, admin, item, "direct_approve", **(opts | {"reason": ""})).status_code == 422
    assert decide(client, admin, item, "direct_approve", verification=verification, reason=reason).status_code == 409

    approved = decide(client, admin, item, "direct_approve", **opts)
    assert approved.status_code == 200, approved.text
    assert approved.json()["course_id"] == second["id"]
    assert decide(client, admin, item, "direct_approve", **opts).status_code == 409
    logs = client.get("/api/admin/logs", headers=admin, params={
        "target_type": "course_application", "target_id": str(item["id"]),
    }).json()["operation_logs"]
    decisions = [record for record in logs if record["action"] == "course_application.direct_approve"]
    assert len(decisions) == 1
    assert decisions[0]["details"] == {"before": "pending_review", "after": "approved", "course_id": second["id"]}


@pytest.mark.parametrize("stage, action", [("review", "return"), ("review", "reject"),
                                           ("confirm", "return"), ("confirm", "reject")])
def test_course_application_transition_privacy_and_audit(client, tokens, stage, action):
    owner, reader, reviewer, admin = (tokens(role) for role in
                                    ("contributor_demo", "reader_demo", "reviewer_demo", "admin_demo"))
    fields = course_fields(name=f"合成状态转换 {stage} {action}", code=f"STATE-{stage}-{action}")
    draft = application(client, owner, fields)
    pending = submit(client, owner, draft)
    assert pending.status_code == 200, pending.text
    item = pending.json()
    private_basis = "审核内部记录：已核对课程大纲中的归属章节。"
    if stage == "confirm":
        verified = decide(client, reviewer, item, "verify", verification=private_basis)
        assert verified.status_code == 200, verified.text
        item = verified.json()
        assert item["status"] == "pending_admin" and item["verification"] == private_basis
        assert client.get("/api/course-applications/queue?stage=pending_admin", headers=reviewer).status_code == 403
        administrative = client.get("/api/course-applications/queue?stage=pending_admin", headers=admin).json()["results"]
        assert next(row for row in administrative if row["id"] == item["id"])["verification"] == private_basis
    actor = admin if stage == "confirm" else reviewer

    assert decide(client, actor, item, action, reason=" ").status_code == 422
    explanation = "验证材料需要记录清楚的课程范围。"
    response = decide(client, actor, item, action, reason=explanation)
    assert response.status_code == 200, response.text
    outcome = response.json()
    status = "returned" if action == "return" else "rejected"
    assert outcome["status"] == status and outcome["decision_stage"] == stage
    assert outcome["version"] == item["version"] + 1
    assert not any(row["id"] == item["id"] for row in client.get(
        "/api/course-applications/queue", headers=actor, params={"stage": item["status"]},
    ).json()["results"])

    rows = client.get("/api/course-applications/mine", headers=owner).json()["results"]
    history = next(row for row in rows if row["id"] == item["id"])
    assert history["status"] == status and history["decision_note"] == explanation
    assert history["submitted_at"] and history["reviewed_at"]
    assert bool(history["decided_at"]) == (stage == "confirm")
    assert history["evidence_note"] == fields["evidence_note"] and history["linked_course"] is None
    assert history["verification"] == "" and history["reviewer_id"] is None and history["decided_by"] is None
    other_history = client.get("/api/course-applications/mine", headers=reader)
    assert other_history.status_code == 200
    assert all(row["id"] != item["id"] for row in other_history.json()["results"])

    changed = client.patch(f"/api/course-applications/{item['id']}", headers=owner,
                           json=fields | {"version": outcome["version"], "evidence_note": "补充新的合成验证依据。"})
    if action == "return":
        assert changed.status_code == 200, changed.text
        resent = submit(client, owner, changed.json())
        assert resent.status_code == 200, resent.text
        assert resent.json()["status"] == "pending_review" and resent.json()["decision_note"] == ""
        assert resent.json()["reviewed_at"] is None and resent.json()["decided_at"] is None
    else:
        assert changed.status_code == 409
        assert submit(client, owner, outcome).status_code == 409

    filters = {"target_type": "course_application", "target_id": item["id"]}
    log_response = client.get("/api/admin/logs", headers=admin, params=filters)
    transitions = [entry for entry in log_response.json()["operation_logs"] if entry["action"] == f"course_application.{action}"]
    assert len(transitions) == 1
    details = transitions[0]["details"]
    assert (details["before"], details["after"]) == (item["status"], status)
    assert "reason" not in details
    assert client.get("/api/admin/logs", headers=owner, params=filters).status_code == 403


def test_visibility_filters_provider_inputs_and_preserves_linked_application(client, tokens, monkeypatch):
    owner, reviewer, admin = (tokens(role) for role in ("contributor_demo", "reviewer_demo", "admin_demo"))
    identity = course_fields(name="合成目录模型边界", school="合成模型校区", code="VIS-MODEL")
    restricted_marker = "COURSE_APPLICATION_PRIVATE_EVIDENCE"
    identity["evidence_note"] += restricted_marker
    pending = submit(client, owner, application(client, owner, identity)).json()
    verified = decide(client, reviewer, pending, "verify", verification="已核对合成课程目录和依据。").json()
    approved = decide(client, admin, verified, "approve")
    assert approved.status_code == 200, approved.text
    app_id, course_id = approved.json()["id"], approved.json()["course_id"]
    catalog = client.get("/api/admin/courses", headers=admin, params={"q": identity["code"]}).json()["results"][0]
    catalog_path = f"/api/admin/courses/{course_id}"
    created_logs = client.get("/api/admin/logs", headers=admin, params={"target_type": "course", "target_id": course_id}).json()["operation_logs"]
    assert any(event["action"] == "course.create" and event["details"]["application_id"] == app_id
               for event in created_logs)

    def add_source(tag, excerpt):
        created = client.post("/api/sources", headers=admin, json={
            "course_id": course_id, "title": f"合成目录资料 {tag}", "term": "2026春",
            "source_type": "external_answer", "url": f"https://example.org/visibility-model/{tag}",
            "claim_group": "编号绳结验证法", "content_excerpt": excerpt,
            "published_at": datetime.now(timezone.utc).date().isoformat(), "permission": "abstract_allowed",
            **SYNTHETIC_PROOF, "permission_basis": "合成数据验收授权", "confirm_reviewed": True,
        })
        assert created.status_code == 200, created.text
        source = created.json()["source"]
        verified_link = client.put(f"/api/sources/{source['id']}/link-status", headers=admin,
                                   json={"link_status": "verified", "reason": "合成资料已核查"})
        assert verified_link.status_code == 200, verified_link.text
        return source

    current = add_source("active", "用双色编号绳结验证法梳理操作顺序并记录实际差异。")
    retired = add_source("retired", "用单色编号绳结验证法记录临时步骤，适用于旧场景。")
    revoked = client.put(f"/api/sources/{retired['id']}/link-status", headers=admin,
                         json={"link_status": "invalid", "reason": "已失效的合成资料"})
    assert revoked.status_code == 200, revoked.text

    embedding_sets, model_sets = [], []

    async def take_embeddings(question, material):
        assert all(restricted_marker not in excerpt for _, excerpt in material)
        embedding_sets.append({source_id for source_id, _ in material})
        return {}

    async def model(messages, **kwargs):
        assert all(restricted_marker not in message["content"] for message in messages)
        material = json.loads(messages[-1]["content"].split("资料（JSON）：", 1)[1])
        codes = {row["source_code"] for row in material}
        model_sets.append(codes)
        return json.dumps({"source_codes": [current["source_code"]] if current["source_code"] in codes else []})

    monkeypatch.setattr(retrieval, "semantic_similarity_map", take_embeddings)
    monkeypatch.setattr(ai, "_chat", model)
    monkeypatch.setattr(ai, "settings", replace(ai.settings, ai_base_url="https://example.invalid",
                                                 ai_api_key="test", ai_model="test"))
    question = "如何使用编号绳结验证法？"
    payload = {"question": question, "course_id": course_id, "term": "2026春"}
    initial = client.post("/api/qa", headers=owner, json=payload).json()
    assert initial["model_mode"] == "configured-model"
    assert [item["id"] for item in initial["citations"]] == [current["id"]]
    assert embedding_sets[-1] == {current["id"]} and model_sets[-1] == {current["source_code"]}

    disabled = client.patch(catalog_path + "/visibility", headers=admin, json={
        "active": False, "reason": "合成停用验收", "version": catalog["version"],
    }).json()
    assert disabled["active"] is False
    assert client.post("/api/qa", headers=owner, json=payload).status_code == 404
    fallback = client.post("/api/qa", headers=owner, json={"question": question}).json()
    assert fallback["citations"] == []
    assert all(not {current["id"], retired["id"]}.intersection(ids) for ids in embedding_sets[1:])
    assert model_sets == [{current["source_code"]}]
    history = client.get(f"/api/answers/{initial['answer_id']}", headers=owner).json()
    assert history["evidence_unavailable"] and history["citations"] == []
    applications = client.get("/api/course-applications/mine", headers=owner).json()["results"]
    preserved = next(item for item in applications if item["id"] == app_id)
    assert preserved["status"] == "approved"
    assert preserved["linked_course"] == {"id": course_id, "name": identity["name"], "active": False}

    restored = client.patch(catalog_path + "/visibility", headers=admin, json={
        "active": True, "reason": "合成恢复验收", "version": disabled["version"],
    }).json()
    assert restored["active"] is True
    eligible = client.post("/api/qa", headers=owner, json=payload).json()
    assert [item["id"] for item in eligible["citations"]] == [current["id"]]
    assert embedding_sets[-1] == {current["id"]} and model_sets[-1] == {current["source_code"]}
    assert client.get(f"/api/sources/{retired['id']}").status_code == 404
