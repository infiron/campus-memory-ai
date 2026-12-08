from concurrent.futures import ThreadPoolExecutor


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


def test_course_application_privacy_and_three_stage_flow(client, tokens):
    owner, reader, reviewer, admin = (
        tokens(name) for name in ("contributor_demo", "reader_demo", "reviewer_demo", "admin_demo")
    )
    details = course_fields()
    assert client.post("/api/course-applications", headers=reader, json=details).status_code == 403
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
        assert client.post(exp + "/confirm", headers=contributor, json={"publication_authorized": True}).status_code == 200
    published = client.post(public_exp + "/review", headers=reviewer, json={"action": "approve", "claim_group": "归纳证明"})
    assert published.status_code == 200, published.text
    source_id = published.json()["experience"]["source_id"]
    public_url = f"/api/sources/{source_id}"
    before = client.get("/api/dashboard").json()
    question = {"question": "如何用琥珀色卡片复习归纳证明？", "course_id": id_, "term": "2026秋"}
    answer = client.post("/api/qa", headers=contributor, json=question).json()
    assert any(row["id"] == source_id for row in answer["citations"])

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
    assert client.get(public_url).status_code == 200
    assert any(row["id"] == source_id for row in client.get("/api/search", params={"course_id":id_}).json()["results"])
    filtered = client.get("/api/admin/courses", headers=admin, params={"q":"VIS-001","school":details["school"]}).json()
    assert [row["id"] for row in filtered["results"]] == [id_]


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

    def fail_approval(session):
        if any(isinstance(row, OperationLog) and row.action == "course_application.approve" for row in session.new):
            raise HTTPException(503, "模拟保存失败")

    event.listen(Session, "before_commit", fail_approval)
    try:
        failed = decide(client, admin, verified, "approve")
        assert failed.status_code == 503, failed.text
    finally:
        event.remove(Session, "before_commit", fail_approval)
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

