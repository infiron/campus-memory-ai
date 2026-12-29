from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, delete, inspect, select, text

from app import database, main
from app.database import SessionLocal
from app.models import Course, Experience, ExperienceEvidenceReply, OperationLog, ReviewLog, SourceRecord, User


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
        review_ids = list(db.scalars(select(ReviewLog.id).where(ReviewLog.experience_id.in_(exp_ids))))
        db.execute(delete(ExperienceEvidenceReply).where(ExperienceEvidenceReply.request_id.in_(review_ids)))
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
    assert first["results"][0]["publication_authorized_at"] is None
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
        body = {"difficulty": "课程学习难点已核对", "confirm": True, "publication_authorized": True}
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
        columns = {column["name"] for column in inspect(backend).get_columns("experiences")}
        assert {"submitted_at", "publication_authorized_at"} <= columns
        with backend.connect() as connection:
            assert connection.execute(text(
                "SELECT id, status, submitted_at, publication_authorized_at FROM experiences"
            )).one() == (
                7, "pending_review", None, None,
            )
    finally:
        backend.dispose()


def test_evidence_reply_requeues_the_same_experience_without_publishing_it(client, tokens, courses):
    owner, reviewer, admin, reader = (tokens(name) for name in (
        "contributor_demo", "reviewer_demo", "admin_demo", "reader_demo",
    ))
    course = courses[0]
    original = "归纳证明复习时，我使用蓝色标签整理了实际步骤。"
    created = client.post("/api/experiences", headers=owner, json={
        "course_id": course, "term": TERM, "raw_text": original,
    })
    assert created.status_code == 200, created.text
    experience_id = created.json()["experience"]["id"]
    path = f"/api/experiences/{experience_id}"
    confirmed = client.post(f"{path}/confirm", headers=owner, json={"difficulty": "归纳证明的复习顺序", "confirm": True, "publication_authorized": True})
    assert confirmed.status_code == 200, confirmed.text
    submitted = confirmed.json()["experience"]
    params = {"experience_id": experience_id}
    reason = "请补充能核查的课程公告出处。"
    decision = {"action": "request_evidence", "reason": reason, "expected_updated_at": submitted["updated_at"]}
    assert client.post(f"{path}/review", headers=owner, json=decision).status_code == 403
    assert client.post(f"{path}/review", headers=reviewer, json=decision | {"reason": "  "}).status_code == 422
    paused = client.post(f"{path}/review", headers=reviewer, json=decision)
    assert paused.status_code == 200, paused.text
    assert paused.json()["experience"]["status"] == "needs_more_evidence"
    assert client.get(QUEUE, headers=reviewer, params=params).json()["total"] == 0
    assert client.post(f"{path}/review", headers=reviewer,
                       json={"action": "approve", "claim_group": "归纳证明复习"}).status_code == 409
    assert client.post(f"{path}/confirm", headers=owner, json={}).status_code == 409
    assert client.patch(path, headers=owner, json={"raw_text": original + "追加说明。"}).status_code == 409

    def mine():
        return next(row for row in client.get("/api/experiences/mine", headers=owner).json()["results"]
                    if row["id"] == experience_id)

    request, = mine()["evidence_requests"]
    assert (request["reason"], request["reply"]) == (reason, None)
    reply_path = f"{path}/evidence-requests/{request['id']}/reply"
    description = "可在课程公告栏的归纳证明复习通知中核查。"
    assert client.post(reply_path, json={"description": description}).status_code == 401
    assert client.post(reply_path, headers=reader, json={"description": description}).status_code == 404
    assert client.post(reply_path, headers=reviewer, json={"description": description}).status_code == 403
    assert client.post(reply_path, headers=owner, json={"description": "  abc  "}).status_code == 422

    ready = Barrier(2)

    def reply():
        ready.wait(timeout=5)
        return client.post(reply_path, headers=owner, json={"description": description})

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(reply), executor.submit(reply)]
        first, second = [future.result(timeout=10) for future in futures]
    assert first.status_code == second.status_code == 200
    exp = first.json()["experience"]
    assert first.json() == second.json()
    assert (exp["id"], exp["status"], exp["raw_text"], exp["difficulty"]) == (
        experience_id, "pending_review", original, submitted["difficulty"],
    )
    assert exp["submitted_at"] > submitted["submitted_at"]
    assert exp["submitted_at"] == exp["evidence_requests"][0]["reply"]["submitted_at"]
    assert exp["publication_authorized_at"] == submitted["publication_authorized_at"]
    assert client.post(reply_path, headers=owner,
                       json={"description": "这是另一份已经迟到的回复。"}).status_code == 409
    current, = client.get(QUEUE, headers=reviewer, params=params).json()["results"]
    assert current["original_raw_text"] == original
    assert current["evidence_requests"] == mine()["evidence_requests"]
    assert current["evidence_requests"][0]["reply"]["description"] == description
    assert client.post(f"{path}/review", headers=reviewer, json=decision).status_code == 409
    assert client.get("/api/search", params={"course_id": course}).json()["total"] == 0
    answer = client.post("/api/qa", json={"course_id": course, "question": "归纳证明如何复习？"})
    assert answer.status_code == 200, answer.text
    assert answer.json()["citations"] == []

    paused_again = client.post(f"{path}/review", headers=reviewer, json=decision | {
        "expected_updated_at": current["updated_at"], "reason": "请补充公告的版本。",
    })
    assert paused_again.status_code == 200, paused_again.text
    _, followup = mine()["evidence_requests"]
    assert followup["id"] != request["id"] and followup["reply"] is None
    replay = client.post(reply_path, headers=owner, json={"description": description})
    assert replay.json()["experience"]["status"] == "needs_more_evidence"
    assert mine()["evidence_requests"][-1]["reply"] is None

    final_reply = client.post(f"{path}/evidence-requests/{followup['id']}/reply", headers=owner,
                              json={"description": "复习通知标注为课程公告第二版。"})
    assert final_reply.status_code == 200, final_reply.text
    approved = client.post(f"{path}/review", headers=reviewer, json={"action": "approve", "claim_group": "归纳证明复习"})
    assert approved.status_code == 200, approved.text
    public = client.get(f"/api/sources/{approved.json()['experience']['source_id']}")
    assert public.status_code == 200 and original in public.text
    assert description not in public.text and reason not in public.text
    audit = client.get("/api/admin/logs", headers=admin,
                       params={"target_type": "experience", "target_id": experience_id}).json()
    replies = [row["details"] for row in audit["operation_logs"] if row["action"] == "experience.reply_evidence"]
    assert replies == [{"request_id": followup["id"]}, {"request_id": request["id"]}]


def test_withdrawn_experience_reopens_privately_and_requires_fresh_approval(client, tokens, courses):
    owner, reviewer, admin = (tokens(name) for name in ("contributor_demo", "reviewer_demo", "admin_demo"))
    course = courses[0]
    original = "归纳魔方复习时用了旧版课堂讲义中的步骤。"
    revised = "归纳魔方复习时改用公开教学公告列出的新版步骤。"
    created = client.post("/api/experiences", headers=owner, json={
        "course_id": course, "term": TERM, "raw_text": original,
    })
    assert created.status_code == 200, created.text
    experience_id = created.json()["experience"]["id"]
    url = f"/api/experiences/{experience_id}"
    review = f"{url}/review"
    approve = {"action": "approve", "claim_group": "归纳魔方复习"}
    withdraw = {"action": "unpublish", "reason": "下架旧版讲义内容。"}
    reopen = {"action": "reopen_revision", "reason": "请核对新版公告后重新送审。"}
    withdrawn_queue = {"queue_status": "withdrawn", "experience_id": experience_id}

    assert client.post(f"{url}/confirm", headers=owner, json={"confirm": True, "publication_authorized": True}).status_code == 200
    assert client.post(review, headers=reviewer, json=reopen).status_code == 409
    approved = client.post(review, headers=reviewer, json=approve)
    assert approved.status_code == 200, approved.text
    source_id = approved.json()["experience"]["source_id"]
    source_url = f"/api/sources/{source_id}"
    qa = {"course_id": course, "term": TERM, "question": "归纳魔方复习该怎么做？"}
    old_answer = client.post("/api/qa", headers=owner, json=qa).json()
    assert [row["id"] for row in old_answer["citations"]] == [source_id]

    assert client.post(review, headers=reviewer, json=withdraw).status_code == 200
    assert client.post(f"{url}/revise", headers=owner).status_code == 409
    assert client.post(review, headers=owner, json=reopen).status_code == 403
    assert client.get(QUEUE, headers=owner, params=withdrawn_queue).status_code == 403
    assert client.post(review, headers=reviewer, json=reopen | {"reason": "  "}).status_code == 422
    entry, = client.get(QUEUE, headers=reviewer, params=withdrawn_queue).json()["results"]
    assert entry["reopen_block_reason"] is None
    expected = reopen | {"expected_updated_at": entry["updated_at"]}
    ready = Barrier(2)

    def reopen_once(headers):
        ready.wait(timeout=5)
        return client.post(review, headers=headers, json=expected)

    with ThreadPoolExecutor(max_workers=2) as executor:
        attempts = [executor.submit(reopen_once, headers) for headers in (reviewer, admin)]
        results = [attempt.result(timeout=10) for attempt in attempts]
    assert sorted(result.status_code for result in results) == [200, 409]
    draft = next(result.json()["experience"] for result in results if result.status_code == 200)
    assert (draft["id"], draft["status"], draft["confirmed"], draft["submitted_at"]) == (
        experience_id, "draft", False, None,
    )
    assert draft["raw_text"] == original
    assert client.get(QUEUE, headers=reviewer, params=withdrawn_queue).json()["total"] == 0
    assert client.post(review, headers=reviewer, json=approve).status_code == 409
    assert client.get(source_url).status_code == 404
    assert client.get("/api/search", params={"course_id": course}).json()["total"] == 0
    assert client.post("/api/qa", json=qa).json()["citations"] == []

    assert client.patch(url, headers=owner, json={"raw_text": revised}).status_code == 200
    assert client.post(f"{url}/confirm", headers=owner, json={"confirm": True, "publication_authorized": True}).status_code == 200
    pending, = client.get(QUEUE, headers=reviewer, params={"experience_id": experience_id}).json()["results"]
    assert (pending["original_raw_text"], pending["raw_text"]) == (original, revised)
    assert [(row["action"], row["reason"]) for row in pending["withdrawal_history"]] == [
        ("unpublish", withdraw["reason"]), ("reopen_revision", reopen["reason"]),
    ]
    assert client.get(source_url).status_code == 404
    republished = client.post(review, headers=reviewer, json=approve)
    assert republished.status_code == 200, republished.text
    assert republished.json()["experience"]["source_id"] == source_id
    assert client.get(source_url).json()["raw_text"] == revised
    history = client.get(f"/api/answers/{old_answer['answer_id']}", headers=owner).json()
    assert history["evidence_unavailable"] and history["citations"] == []
    audit = client.get("/api/admin/logs", headers=admin,
                       params={"target_type": "experience", "target_id": experience_id}).json()
    entries = [row for row in audit["operation_logs"] if row["action"] == "experience.reopen_revision"]
    assert len(entries) == 1 and "withdrawal_reason" not in entries[0]["details"]
    history = client.get(f"/api/admin/logs/{entries[0]['id']}/domain-history", headers=admin).json()
    assert history["details"]["withdrawal_reason"] == withdraw["reason"]

    assert client.post(review, headers=reviewer, json=withdraw).status_code == 200
    with SessionLocal() as db:
        db.get(Course, course).active = False
        db.commit()
    assert client.post(review, headers=reviewer, json=reopen).status_code == 409
    with SessionLocal() as db:
        db.get(Course, course).active = True
        db.commit()
    revoked = client.put(f"{source_url}/permission", headers=admin,
                         json={"permission": "prohibited", "reason": "撤销旧版正文使用许可。"})
    assert revoked.status_code == 200, revoked.text
    blocked, = client.get(QUEUE, headers=reviewer, params=withdrawn_queue).json()["results"]
    assert "全文使用许可" in blocked["reopen_block_reason"]
    assert client.post(review, headers=admin, json=reopen).status_code == 409


@pytest.mark.parametrize("previously_published", [False, True])
def test_rejected_experience_can_only_be_reopened_by_administrators(client, tokens, courses, previously_published):
    owner, reviewer, admin, super_admin = (tokens(name) for name in (
        "contributor_demo", "reviewer_demo", "admin_demo", "super_admin_demo",
    ))
    course = courses[0]
    original = "递推证明复习时参考了旧版练习册。"
    revised = "递推证明复习时参考更新后的课程练习。"
    created = client.post("/api/experiences", headers=owner,
                          json={"course_id": course, "term": TERM, "raw_text": original})
    assert created.status_code == 200, created.text
    exp_id = created.json()["experience"]["id"]
    path = f"/api/experiences/{exp_id}"
    review = f"{path}/review"
    approve = {"action": "approve", "claim_group": "递推证明复习"}
    assert client.post(f"{path}/confirm", headers=owner, json={"confirm": True, "publication_authorized": True}).status_code == 200
    old_source = None
    if previously_published:
        published = client.post(review, headers=reviewer, json=approve)
        assert published.status_code == 200, published.text
        old_source = published.json()["experience"]["source_id"]
        assert client.post(f"{path}/revise", headers=owner).status_code == 200
        assert client.post(f"{path}/confirm", headers=owner, json={"confirm": True, "publication_authorized": True}).status_code == 200

    rejected = {"action": "reject", "reason": "旧版练习册的适用范围不明确。"}
    assert client.post(review, headers=reviewer, json=rejected).status_code == 200
    params = {"queue_status": "rejected", "experience_id": exp_id}
    for account in (owner, reviewer):
        assert client.get(QUEUE, headers=account, params=params).status_code == 403
    for account in (admin, super_admin):
        entry, = client.get(QUEUE, headers=account, params=params).json()["results"]
        assert entry["reopen_block_reason"] is None
        assert entry["rejection_history"][0]["reason"] == rejected["reason"]

    reopen = {"action": "reopen_rejected", "reason": "有新版课程材料可核对。",
              "expected_updated_at": entry["updated_at"]}
    for account in (owner, reviewer):
        assert client.post(review, headers=account, json=reopen).status_code == 403
    assert client.post(review, headers=reviewer, json=reopen | {"action": "reopen_revision"}).status_code == 409
    assert client.post(review, headers=admin, json=reopen | {"reason": "  "}).status_code == 422
    assert client.post(f"{path}/confirm", headers=owner, json={}).status_code == 409

    ready = Barrier(2)

    def attempt(account):
        ready.wait(timeout=5)
        return client.post(review, headers=account, json=reopen)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(attempt, account) for account in (admin, super_admin)]
        results = [future.result(timeout=10) for future in futures]
    assert sorted(row.status_code for row in results) == [200, 409]
    draft = next(row.json()["experience"] for row in results if row.status_code == 200)
    assert (draft["id"], draft["status"], draft["confirmed"], draft["submitted_at"], draft["source_id"]) == (
        exp_id, "draft", False, None, old_source,
    )
    assert client.get(QUEUE, headers=admin, params=params).json()["total"] == 0
    assert client.post(review, headers=admin, json=approve).status_code == 409
    assert client.get("/api/search", params={"course_id": course}).json()["total"] == 0
    if old_source:
        assert client.get(f"/api/sources/{old_source}").status_code == 404

    mine = next(row for row in client.get("/api/experiences/mine", headers=owner).json()["results"]
                if row["id"] == exp_id)
    assert [(row["action"], row["reason"]) for row in mine["rejection_history"]] == [
        ("reject", rejected["reason"]), ("reopen_rejected", reopen["reason"]),
    ]
    assert client.patch(path, headers=owner, json={"raw_text": revised}).status_code == 200
    assert client.post(f"{path}/confirm", headers=owner, json={"confirm": True, "publication_authorized": True}).status_code == 200
    queued, = client.get(QUEUE, headers=reviewer, params={"experience_id": exp_id}).json()["results"]
    assert (queued["original_raw_text"], queued["raw_text"]) == (original, revised)
    assert queued["rejection_history"] == mine["rejection_history"]
    assert client.get("/api/search", params={"course_id": course}).json()["total"] == 0
    approved = client.post(review, headers=reviewer, json=approve)
    assert approved.status_code == 200, approved.text
    source_id = approved.json()["experience"]["source_id"]
    assert source_id is not None
    if old_source is not None:
        assert source_id == old_source
    public = client.get(f"/api/sources/{source_id}")
    assert public.json()["raw_text"] == revised
    assert rejected["reason"] not in public.text and reopen["reason"] not in public.text
    audit = client.get("/api/admin/logs", headers=admin,
                       params={"target_type": "experience", "target_id": exp_id}).json()["operation_logs"]
    reopened, = [row for row in audit if row["action"] == "experience.reopen_rejected"]
    assert "rejection_reason" not in reopened["details"]
    history = client.get(f"/api/admin/logs/{reopened['id']}/domain-history", headers=admin).json()
    assert history["details"]["rejection_reason"] == rejected["reason"]


@pytest.mark.parametrize(("conflict", "course_change"), [(False, False), (True, False), (False, True), (True, True)])
def test_approval_requires_reason_only_for_selected_flags(client, tokens, courses, conflict, course_change):
    owner, reviewer, admin = (tokens(name) for name in ("contributor_demo", "reviewer_demo", "admin_demo"))
    course = courses[0]
    created = client.post("/api/experiences", headers=owner, json={
        "course_id": course, "term": TERM, "raw_text": "复习归纳证明时需要按章整理辅助练习。",
    })
    assert created.status_code == 200, created.text
    exp_id = created.json()["experience"]["id"]
    path = f"/api/experiences/{exp_id}"
    assert client.post(f"{path}/confirm", headers=owner, json={"confirm": True, "publication_authorized": True}).status_code == 200
    group = "归纳证明复习"
    flags = {"unresolved_conflict": conflict, "major_course_change": course_change}
    approval = {"action": "approve", "claim_group": f" {group} ", **flags}
    audit_params = {"target_type": "experience", "target_id": exp_id}
    reason = ""
    if conflict or course_change:
        for missing in ({}, {"reason": " \t\n "}):
            response = client.post(f"{path}/review", headers=reviewer, json=approval | missing)
            assert response.status_code == 422 and "标记依据" in response.json()["detail"]
        pending, = client.get(QUEUE, headers=reviewer, params={"experience_id": exp_id}).json()["results"]
        assert pending["source_id"] is None
        before = client.get("/api/admin/logs", headers=admin, params=audit_params).json()
        assert all(row["action"] != "experience.approve" for row in before["operation_logs"])
        assert all(row["action"] != "approve" for row in before["review_logs"])
        reason = "已核对课程说明，保留有明确学期边界的复习参考。"
        approval["reason"] = f" {reason} "

    outcome = client.post(f"{path}/review", headers=reviewer, json=approval)
    assert outcome.status_code == 200, outcome.text
    experience = outcome.json()["experience"]
    assert experience["status"] == "published"
    with SessionLocal() as db:
        source = db.get(SourceRecord, experience["source_id"])
        assert source.claim_group == group
        assert (source.unresolved_conflict, source.major_course_change) == (conflict, course_change)
    audit = client.get("/api/admin/logs", headers=admin, params=audit_params).json()
    operation, = [row for row in audit["operation_logs"] if row["action"] == "experience.approve"]
    assert operation["details"] == flags
    history = client.get(f"/api/admin/logs/{operation['id']}/domain-history", headers=admin).json()
    assert history["details"] == {"reason": reason, "claim_group": group, **flags}
    review_log, = [row for row in audit["review_logs"] if row["action"] == "approve"]
    assert review_log["reason"] == ""


@pytest.mark.parametrize("legacy", [False, True])
def test_contributor_can_correct_metadata_and_course_locks_after_publication(client, tokens, courses, monkeypatch, legacy):
    owner, reviewer = (tokens(name) for name in ("contributor_demo", "reviewer_demo"))
    first_course, other_course, disabled_course = courses
    requests = []

    async def extract(text, course_name, term):
        requests.append((text, course_name, term))
        return dict.fromkeys(("difficulty", "assignments", "assessment", "advice"), f"整理范围 {term}"), "rule-fallback"

    monkeypatch.setattr(main, "_extract_draft", extract)
    original = {
        "course_id": first_course, "term": TERM, "raw_text": "复习时使用编号卡片整理证明。",
        "author_visibility": "anonymous",
    }
    headers = owner | {"Idempotency-Key": uuid4().hex}
    created = client.post("/api/experiences", headers=headers, json=original)
    assert created.status_code == 200, created.text
    exp_id = created.json()["experience"]["id"]
    url = f"/api/experiences/{exp_id}"
    if legacy:
        with SessionLocal() as db:
            db.get(Experience, exp_id).original_metadata = None
            db.commit()

    assert client.patch(url, headers=owner, json={"course_id": disabled_course}).status_code == 404
    assert client.patch(url, headers=owner, json={"term": "   "}).status_code == 422
    assert client.post(f"{url}/confirm", headers=owner, json={"course_id": other_course}).status_code == 409
    changed = {"course_id": other_course, "term": "2027春", "author_visibility": "display_name"}
    updated = client.patch(url, headers=owner, json=changed)
    assert updated.status_code == 200, updated.text
    draft = updated.json()["experience"]
    assert {key: draft[key] for key in changed} == changed
    assert draft["raw_text"] == original["raw_text"]
    assert draft["difficulty"] == "整理范围 2027春"
    assert requests[-1] == (original["raw_text"], draft["course_name"], "2027春")

    replay = client.post("/api/experiences", headers=headers, json=original)
    assert replay.status_code == 200 and replay.json()["experience"] == draft
    altered_retry = client.post("/api/experiences", headers=headers, json=original | changed)
    assert altered_retry.status_code == 409
    assert client.post(f"{url}/confirm", headers=owner, json={"difficulty": draft["difficulty"], "confirm": True, "publication_authorized": True}).status_code == 200
    assert client.patch(url, headers=owner, json={"term": "2027秋"}).status_code == 409
    entry, = client.get(QUEUE, headers=reviewer, params={"experience_id": exp_id, "course_id": other_course}).json()["results"]
    assert entry["original_raw_text"] == original["raw_text"]
    before = entry["metadata_comparison"]
    assert before["baseline"] == "original"
    assert all(before["previous"][key] == original[key] for key in changed)

    approve = {"action": "approve", "claim_group": "编号卡片复习"}
    published = client.post(f"{url}/review", headers=reviewer, json=approve)
    assert published.status_code == 200, published.text
    source_id = published.json()["experience"]["source_id"]
    public_url = f"/api/sources/{source_id}"
    public = client.get(public_url).json()
    assert public["term"] == "2027春" and "2027春" in public["title"]
    assert public["author"] == draft["submitter_name"]
    started = client.post(f"{url}/revise", headers=owner)
    assert started.status_code == 200 and started.json()["course_locked"] is True
    assert client.patch(url, headers=owner, json={"course_id": first_course, "term": TERM}).status_code == 409
    assert client.get(url, headers=owner).json()["term"] == "2027春"
    assert client.get(public_url).status_code == 404

    corrected = client.patch(url, headers=owner, json={"term": TERM, "author_visibility": "anonymous"})
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["experience"]["course_id"] == other_course
    with SessionLocal() as db:
        source = db.get(SourceRecord, source_id)
        assert (source.term, source.author) == (public["term"], public["author"])
    assert client.post(f"{url}/confirm", headers=owner, json={"confirm": True, "publication_authorized": True}).status_code == 200
    entry, = client.get(QUEUE, headers=reviewer, params={"experience_id": exp_id}).json()["results"]
    assert entry["metadata_comparison"]["baseline"] == "published"
    assert entry["metadata_comparison"]["previous"]["term"] == "2027春"
    assert entry["metadata_comparison"]["previous"]["author_visibility"] == "display_name"
    assert client.get(public_url).status_code == 404
    republished = client.post(f"{url}/review", headers=reviewer, json=approve)
    assert republished.status_code == 200, republished.text
    assert republished.json()["experience"]["source_id"] == source_id
    latest = client.get(public_url).json()
    assert latest["author"] == "匿名贡献者" and latest["term"] == TERM and TERM in latest["title"]
    assert latest["raw_text"] == original["raw_text"]


def test_publication_authorization_is_required_for_each_submission(client, tokens, courses, monkeypatch):
    owner, reviewer, admin = (tokens(name) for name in ("contributor_demo", "reviewer_demo", "admin_demo"))
    payload = {"course_id": courses[0], "term": TERM, "raw_text": "我用不同颜色的练习卡片准备课堂证明。"}
    created = client.post("/api/experiences", headers=owner, json=payload)
    assert created.status_code == 200, created.text
    exp = created.json()["experience"]
    assert exp["status"] == "draft" and exp["publication_authorized_at"] is None
    path = f"/api/experiences/{exp['id']}"
    confirm = f"{path}/confirm"
    assert client.patch(path, headers=owner, json={"advice": "先整理关键定义再做题"}).status_code == 200

    for invalid in ({}, {"publication_authorized": False}, {"publication_authorized": "true"}):
        refused = client.post(confirm, headers=owner, json={"confirm": True, **invalid})
        assert refused.status_code == 422, refused.text
    draft = client.get(path, headers=owner).json()
    assert draft["status"] == "draft" and draft["publication_authorized_at"] is None
    params = {"target_type": "experience", "target_id": exp["id"]}
    assert client.get("/api/admin/logs", headers=admin, params=params).json()["operation_logs"] == []

    now = main.utcnow()
    monkeypatch.setattr(main, "utcnow", lambda: now)
    accepted = {"confirm": True, "publication_authorized": True}
    submitted = client.post(confirm, headers=owner, json=accepted)
    assert submitted.status_code == 200, submitted.text
    first_stamp = now.isoformat()
    assert submitted.json()["experience"]["publication_authorized_at"] == first_stamp
    assert client.post(confirm, headers=owner, json=accepted).status_code == 409
    assert client.post(f"{path}/review", headers=reviewer, json={
        "action": "return", "reason": "请补充使用卡片的具体做法。",
    }).status_code == 200
    assert client.post(confirm, headers=owner, json={"confirm": True}).status_code == 422
    assert client.get(path, headers=owner).json()["status"] == "returned"

    now += timedelta(minutes=5)
    sent_again = client.post(confirm, headers=owner, json=accepted)
    assert sent_again.status_code == 200, sent_again.text
    queued, = client.get(QUEUE, headers=reviewer, params={"experience_id": exp["id"]}).json()["results"]
    assert queued["publication_authorized_at"] == now.isoformat()
    logs = client.get("/api/admin/logs", headers=admin, params=params).json()["operation_logs"]
    statements = [row["details"] for row in logs if row["action"] == "experience.submit_for_review"]
    assert statements == [
        {"publication_statement_version": 1, "publication_authorized_at": timestamp}
        for timestamp in (now.isoformat(), first_stamp)
    ]


def test_review_submission_requires_explicit_boolean_confirmation_and_keeps_saved_fields(client, tokens, courses):
    owner = tokens("contributor_demo")
    reviewer = tokens("reviewer_demo")
    created = client.post("/api/experiences", headers=owner, json={
        "course_id": courses[0], "term": TERM, "raw_text": "用不同符号记录证明推导过程和复查结果。",
    })
    assert created.status_code == 200, created.text
    draft_id = created.json()["experience"]["id"]
    path = f"/api/experiences/{draft_id}"
    fields = {"difficulty": "识别隐含条件", "assignments": "独立核对两个例题",
              "assessment": "没有提到考核比例", "advice": "逐步复核每条条件"}
    saved = client.patch(path, headers=owner, json=fields)
    assert saved.status_code == 200 and saved.json()["experience"]["status"] == "draft"

    for confirmation in ({}, {"confirm": False}, {"confirm": "true"}, {"confirm": 1}, {"confirm": None}):
        denied = client.post(f"{path}/confirm", headers=owner, json={"publication_authorized": True, **confirmation})
        assert denied.status_code == 422, denied.text
    draft = client.get(path, headers=owner).json()
    assert draft["status"] == "draft" and not draft["confirmed"] and draft["publication_authorized_at"] is None
    assert {key: draft[key] for key in fields} == fields
    queue = client.get(QUEUE, headers=reviewer, params={"experience_id": draft_id}).json()
    assert not queue["results"]

    valid = {"confirm": True, "publication_authorized": True}
    accepted = client.post(f"{path}/confirm", headers=owner, json=valid)
    assert accepted.status_code == 200, accepted.text
    pending = accepted.json()["experience"]
    assert pending["status"] == "pending_review" and pending["confirmed"]
    assert {key: pending[key] for key in fields} == fields
    returned = client.post(f"{path}/review", headers=reviewer, json={"action": "return", "reason": "请再核对具体条件"})
    assert returned.status_code == 200, returned.text
    denied = client.post(f"{path}/confirm", headers=owner, json={"publication_authorized": True})
    assert denied.status_code == 422
    assert client.get(path, headers=owner).json()["status"] == "returned"
    assert client.post(f"{path}/confirm", headers=owner, json=valid).status_code == 200


def test_concurrent_withdrawal_updates_public_views_and_audit_once(client, tokens, courses):
    owner, reviewer, admin = (tokens(role) for role in ("contributor_demo", "reviewer_demo", "admin_demo"))
    course_id = courses[0]
    created = client.post("/api/experiences", headers=owner, json={
        "course_id": course_id, "term": TERM, "experience_date": "2026-10-15",
        "raw_text": "用湖蓝方块编号记录推导步骤，并逐条核对遗漏的前提。",
    })
    assert created.status_code == 200, created.text
    experience_id = created.json()["experience"]["id"]
    path = f"/api/experiences/{experience_id}"
    assert client.post(f"{path}/confirm", headers=owner,
                       json={"confirm": True, "publication_authorized": True}).status_code == 200
    review = f"{path}/review"
    published = client.post(review, headers=reviewer, json={"action": "approve", "claim_group": "湖蓝方块编号"})
    assert published.status_code == 200, published.text
    source_id = published.json()["experience"]["source_id"]
    question = {"question": "如何使用湖蓝方块编号？", "course_id": course_id, "term": TERM}
    answer = client.post("/api/qa", headers=owner, json=question).json()
    assert any(item["id"] == source_id for item in answer["citations"])
    assert client.post(review, headers=reviewer, json={"action": "unpublish", "reason": " "}).status_code == 422
    body = {"action": "unpublish", "reason": "合成资料已撤回核实。"}
    assert client.post(review, headers=owner, json=body).status_code == 403
    ready = Barrier(2)

    def withdraw(actor):
        ready.wait(timeout=5)
        return client.post(review, headers=actor, json=body)

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = [executor.submit(withdraw, actor) for actor in (reviewer, admin)]
        assert sorted(response.result(timeout=10).status_code for response in responses) == [200, 409]

    assert client.get(f"/api/sources/{source_id}").status_code == 404
    assert not client.get("/api/search", params={"course_id": course_id}).json()["results"]
    assert not client.get("/api/credibility", params={"course_id": course_id}).json()["results"]
    assert not client.post("/api/qa", json=question).json()["citations"]
    history = client.get(f"/api/answers/{answer['answer_id']}", headers=owner).json()
    assert history["evidence_unavailable"] and history["citations"] == []
    private = client.get(path, headers=owner).json()
    assert private["status"] == "withdrawn" and private["review_reason"] == body["reason"]
    with SessionLocal() as db:
        review_rows = db.scalars(select(ReviewLog).where(ReviewLog.experience_id == experience_id,
                                                        ReviewLog.action == "unpublish")).all()
        logs = db.scalars(select(OperationLog).where(OperationLog.target_type == "experience",
                                                    OperationLog.target_id == str(experience_id),
                                                    OperationLog.action == "experience.unpublish")).all()
        assert len(review_rows) == len(logs) == 1
        from app.audit_privacy import domain_details
        assert review_rows[0].reason == domain_details(db, logs[0])["reason"] == body["reason"]
        assert "reason" not in logs[0].details
