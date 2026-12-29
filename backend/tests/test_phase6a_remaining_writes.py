from dataclasses import replace

from sqlalchemy import func, select

from app.database import SessionLocal
from app.models import Course, Feedback, OperationLog, SourceRecord, User, WorkflowAppeal
from app.services import workflow_queue
from test_course_management import course_fields, register
from test_feedback_supplements import create_case, request_evidence
from test_source_governance import register as register_source


def snapshot(model, target_id, audit_type):
    with SessionLocal() as db:
        row = db.get(model, target_id)
        state = tuple(getattr(row, col.key) for col in row.__table__.columns)
        audits = db.scalars(select(OperationLog).where(
            OperationLog.target_type == audit_type, OperationLog.target_id == str(target_id)
        ).order_by(OperationLog.id)).all()
        return state, [tuple(getattr(log, col.key) for col in log.__table__.columns) for log in audits]


def test_feedback_and_appeal_writes_recheck_actor_and_current_state(client, tokens, monkeypatch):
    monkeypatch.setattr(workflow_queue, "settings",
                        replace(workflow_queue.settings, ai_workflow_orchestration=True))
    owner, peer, reviewer, admin, revoked_resolver = (tokens(name) for name in (
        "reader_demo", "contributor_demo", "reviewer_demo", "admin_demo", "super_admin_demo"
    ))
    case, _ = create_case(client, owner)
    # Appeal eligibility is limited to synthetic workflow decisions.
    with SessionLocal.begin() as db:
        db.get(Feedback, case).demo_review = True
    url = f"/api/feedback/{case}"
    timestamp = request_evidence(client, url, reviewer, "请核对合成案例中的学期。")
    reply = {"description": "补充课程公告中已核对的学期信息。", "requested_at": timestamp}
    before = snapshot(Feedback, case, "feedback")
    for headers, status in ((None, 401), (peer, 404), (admin, 404), (reviewer, 404)):
        assert client.post(url + "/supplements", headers=headers, json=reply).status_code == status
        assert snapshot(Feedback, case, "feedback") == before
    assert client.post(url + "/supplements", headers=owner, json=reply).status_code == 200
    close = {"status": "maintained", "handling_note": "复核合成记录后维持原结论。"}
    assert client.patch(url, headers=reviewer, json=close).status_code == 200
    before = snapshot(Feedback, case, "feedback")
    assert client.post(url + "/supplements", headers=owner, json=reply | {
        "description": "结案后不能再补充另一项材料。"
    }).status_code == 409
    assert client.patch(url, headers=owner, json=close).status_code == 403
    assert snapshot(Feedback, case, "feedback") == before

    path = "/api/ai-workflow/appeals"
    decisions = client.get(path, headers=owner).json()["decisions"]
    decision = next(row for row in decisions if row["workflow"] == "feedback" and row["target_id"] == case)
    body = {"decision_id": decision["id"], "reason": "请独立复核这条合成处理结论。"}
    assert client.post(path, json=body).status_code == 401
    assert client.post(path, headers=peer, json=body).status_code == 404
    revoked_owner = tokens("reader_demo")
    assert client.post("/api/auth/logout", headers=revoked_owner).status_code == 204
    assert client.post(path, headers=revoked_owner, json=body).status_code == 401
    with SessionLocal() as db:
        assert db.scalar(select(WorkflowAppeal).where(WorkflowAppeal.decision_id == decision["id"])) is None
    opened = client.post(path, headers=owner, json=body)
    assert opened.status_code == 201, opened.text
    appeal_id = opened.json()["id"]
    resolve = f"{path}/{appeal_id}"
    outcome = {"outcome": "upheld", "reason": "独立复核后维持合成处理结论。"}
    appeal_before = snapshot(WorkflowAppeal, appeal_id, "workflow_appeal")
    assert client.post(path, headers=owner, json=body | {"reason": "另一个不应覆盖原申诉的理由。"}).status_code == 409
    assert client.post("/api/auth/logout", headers=revoked_resolver).status_code == 204
    for headers, status in ((None, 401), (owner, 403), (reviewer, 403), (revoked_resolver, 401)):
        assert client.patch(resolve, headers=headers, json=outcome).status_code == status
    assert snapshot(WorkflowAppeal, appeal_id, "workflow_appeal") == appeal_before
    assert client.patch(resolve, headers=admin, json=outcome).status_code == 200
    after = snapshot(WorkflowAppeal, appeal_id, "workflow_appeal")
    assert client.patch(resolve, headers=admin, json=outcome | {"outcome": "restoration_review"}).status_code == 409
    assert snapshot(WorkflowAppeal, appeal_id, "workflow_appeal") == after
    assert snapshot(Feedback, case, "feedback") == before


def test_privileged_mutations_reject_revoked_roles_and_stale_versions(client, tokens):
    admin, reviewer, reader = (tokens(name) for name in ("admin_demo", "reviewer_demo", "reader_demo"))
    revoked = tokens("admin_demo")
    assert client.post("/api/auth/logout", headers=revoked).status_code == 204
    course = register(client, admin, course_fields(code="AUTH-NEXT-VERSION"))
    source = register_source(client, admin, "合成权限与版本审核来源")
    course_path = f"/api/admin/courses/{course['id']}/visibility"
    source_path = f"/api/sources/{source['id']}/link-status"
    toggle = {"active": False, "version": course["version"], "reason": "核查合成目录停用。"}
    invalidate = {"link_status": "invalid", "expected_updated_at": source["updated_at"],
                  "reason": "核查合成来源失效。"}

    def current():
        return snapshot(Course, course["id"], "course"), snapshot(SourceRecord, source["id"], "source")

    before = current()
    for headers, status in ((None, 401), (reviewer, 403), (reader, 403), (revoked, 401)):
        assert client.patch(course_path, headers=headers, json=toggle).status_code == status
        assert client.put(source_path, headers=headers, json=invalidate).status_code == status
    assert current() == before
    with SessionLocal.begin() as db:
        account = db.scalar(select(User).where(User.username == "admin_demo"))
        old_roles = account.roles
        account.roles = ["reader"]
    try:
        assert client.patch(course_path, headers=admin, json=toggle).status_code == 403
        assert client.put(source_path, headers=admin, json=invalidate).status_code == 403
        assert current() == before
    finally:
        with SessionLocal.begin() as db:
            db.scalar(select(User).where(User.username == "admin_demo")).roles = old_roles
    assert client.patch(course_path, headers=admin, json=toggle).status_code == 200
    assert client.put(source_path, headers=admin, json=invalidate).status_code == 200
    after = current()
    assert after != before
    assert client.patch(course_path, headers=admin, json=toggle | {"active": True}).status_code == 409
    assert client.put(source_path, headers=admin, json=invalidate | {"link_status": "verified"}).status_code == 409
    assert current() == after





def test_feedback_trimmed_length_and_privacy_boundaries(client, tokens):
    owner = tokens("reader_demo")
    source = next(row for row in client.get("/api/search").json()["results"]
                  if row["source_code"] == "M1")
    payload = {"target_type": "source", "target_id": source["id"], "category": "incorrect"}

    def count():
        with SessionLocal() as db:
            return db.scalar(select(func.count()).select_from(Feedback))

    before = count()
    for description in ("", "    ", " 校验文字 ", "测" * 3001):
        response = client.post("/api/feedback", headers=owner, json=payload | {"description": description})
        assert response.status_code == 422, response.text
    response = client.post("/api/feedback", headers=owner, json=payload | {
        "description": "合成个人电邮验收 sample-contact@example.org"
    })
    assert response.status_code == 422
    assert "私人联系方式" in response.json()["detail"]
    assert count() == before
    for description in ("校验文字甲", "测" * 3000):
        response = client.post("/api/feedback", headers=owner, json=payload | {
            "description": f"  {description}  "
        })
        assert response.status_code == 200, response.text
        with SessionLocal() as db:
            assert db.get(Feedback, response.json()["feedback_id"]).description == description
    assert count() == before + 2


def test_appeal_committed_replays_keep_one_open_and_resolution_audit(client, tokens, monkeypatch):
    monkeypatch.setattr(workflow_queue, "settings",
                        replace(workflow_queue.settings, ai_workflow_orchestration=True))
    roles = {role: tokens(role + "_demo") for role in ("reader", "reviewer", "contributor")}
    case, _ = create_case(client, roles["reader"])
    with SessionLocal.begin() as db:
        db.get(Feedback, case).demo_review = True
    assert client.patch(f"/api/feedback/{case}", headers=roles["reviewer"], json={
        "status": "maintained", "handling_note": "合成复核维持原有结论。",
    }).status_code == 200
    endpoint = "/api/ai-workflow/appeals"
    decisions = client.get(endpoint, headers=roles["reader"]).json()["decisions"]
    decision = next(row for row in decisions if row["workflow"] == "feedback" and row["target_id"] == case)
    body = {"decision_id": decision["id"], "reason": "请重新核对合成依据。"}
    resolver = tokens("super_admin_demo")
    first = client.post(endpoint, headers=roles["reader"], json=body)
    assert first.status_code == 201
    initial = first.json()
    retry = client.post(endpoint, headers=roles["reader"], json=body)
    assert retry.status_code == 201 and retry.json() == initial
    path = f"{endpoint}/{initial['id']}"
    before = snapshot(WorkflowAppeal, initial["id"], "workflow_appeal")
    assert client.post(endpoint, headers=roles["contributor"], json=body).status_code == 404
    assert snapshot(WorkflowAppeal, initial["id"], "workflow_appeal") == before
    outcome = {"outcome": "upheld", "reason": "合成复核维持原决定。"}
    resolved = client.patch(path, headers=resolver, json=outcome)
    assert resolved.status_code == 200
    after = snapshot(WorkflowAppeal, initial["id"], "workflow_appeal")
    replay = client.patch(path, headers=resolver, json=outcome)
    assert replay.status_code == 200 and replay.json() == resolved.json()
    assert snapshot(WorkflowAppeal, initial["id"], "workflow_appeal") == after
    history = client.get(endpoint, headers=roles["reader"]).json()["appeals"]
    assert [row for row in history if row["decision_id"] == decision["id"]] == [resolved.json()]
    with SessionLocal() as db:
        actions = db.scalars(select(OperationLog.action).where(
            OperationLog.target_type == "workflow_appeal", OperationLog.target_id == str(initial["id"])
        ).order_by(OperationLog.id)).all()
    assert actions == ["workflow_appeal.open", "workflow_appeal.resolve"]
