from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json

import pytest
from sqlalchemy import event, select

from app.database import SessionLocal
from app.models import Course, CourseApplication, CourseAutomaticAdmission, CourseVerificationReport, OperationLog
from app.services import course_verification as verification, llm
from test_course_management import application, decide, register, submit
from test_course_verification import enrolled, fake_result, fields, mock_provider, official, pilot, root, run


@pytest.fixture
def execution(pilot, monkeypatch):
    monkeypatch.setattr(verification, "settings", replace(verification.settings, ai_course_auto_execution=True))
    return pilot


def revoke(pilot, item, evidence_id):
    client, roles = pilot
    return client.post(f"{root(item)}/official-evidence/{evidence_id}/revoke",
                       headers=roles["admin"], json={"reason": "合成记录撤回"})


def test_auto_approval_atomic_and_single_under_concurrency(execution, mock_provider):
    client, roles = execution
    raw = fields("AUTO")
    item = enrolled(execution, raw)
    proof = official(execution, item, raw)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run(execution, item), range(2)))
    assert sorted(response.status_code for response in results) == [200, 409]
    report = next(response.json() for response in results if response.status_code == 200)
    assert report["state"] == "executed" and len(mock_provider) == 1
    course_id = report["execution"]["course_id"]
    assert report["execution"]["action"] == "approved" and "citations" not in report
    with SessionLocal() as db:
        row = db.get(CourseApplication, item["id"])
        course = db.get(Course, course_id)
        assert (row.status, row.course_id, row.version) == ("approved", course.id, item["version"] + 1)
        assert row.decided_by is None and row.decided_at
        assert (course.name, course.school, course.code) == (raw["name"], raw["school"], raw["code"])
        assert course.active and not course.evidence_url and not course.evidence_note
        admission = db.scalar(select(CourseAutomaticAdmission).where(CourseAutomaticAdmission.course_id == course.id))
        assert (admission.application_id, admission.report_id, admission.support_ids) == (row.id, report["id"], [proof])
        audit = db.scalar(select(OperationLog).where(
            OperationLog.action == "course_application.auto_approved", OperationLog.target_id == str(row.id)))
        assert audit.actor_id is None and audit.details["actor_type"] == "system"
        saved = db.get(CourseVerificationReport, report["id"])
        assert saved.result["provider"]["model"] == llm.GLM_MODEL and saved.result["citations"]
    mine = client.get("/api/course-applications/mine", headers=roles["contributor"]).json()["results"]
    assert next(row for row in mine if row["id"] == item["id"])["course_id"] == course_id
    assert client.get(root(item) + "/course-verification", headers=roles["contributor"]).status_code == 403


@pytest.mark.parametrize("gap", ["missing_code", "missing_official", "missing_official_code"])
def test_automatic_targeted_return_and_unchanged_resubmission(execution, mock_provider, gap):
    client, roles = execution
    raw = fields(gap, **({"code": ""} if gap == "missing_code" else {}))
    item = enrolled(execution, raw)
    if gap == "missing_official_code":
        official(execution, item, raw | {"code": ""})
    report = run(execution, item).json()
    assert report["state"] == "executed" and report["execution"]["gap"] == gap
    assert run(execution, item).status_code == 409
    mine = client.get("/api/course-applications/mine", headers=roles["contributor"]).json()["results"]
    returned = next(row for row in mine if row["id"] == item["id"])
    assert returned["status"] == "returned" and "官方" in returned["decision_note"] and not returned["course_id"]
    retry = submit(client, roles["contributor"], returned)
    assert retry.status_code == 200
    assert run(execution, retry.json()).json()["state"] == "supplement"
    assert not mock_provider
    with SessionLocal() as db:
        assert db.get(CourseApplication, item["id"]).status == "pending_review"
        audits = db.scalars(select(OperationLog).where(
            OperationLog.action == "course_application.auto_returned", OperationLog.target_id == str(item["id"]))).all()
        assert len(audits) == 1 and audits[0].details["gap"] == gap


@pytest.mark.parametrize("case, expected", [
    ("unauthorized", "executed"), ("conflict", "conflict"), ("exact_duplicate", "duplicate"),
    ("semantic_duplicate", "possible_duplicate"), ("outage", "unavailable"),
    ("malformed", "unavailable"), ("insufficient", "supplement"), ("in_flight", "recommend"),
])
def test_nonqualifying_evidence_and_duplicates(execution, mock_provider, monkeypatch, case, expected):
    client, roles = execution
    raw = fields(case)
    item = enrolled(execution, raw)
    official(execution, item, raw | ({"school": "不同院校"} if case == "conflict" else {}),
             authorized_for_ai=case != "unauthorized")
    if case == "exact_duplicate":
        register(client, roles["admin"], raw)
    if case == "semantic_duplicate":
        duplicate = register(client, roles["admin"], fields("NEAR", school=raw["school"]))
        async def semantic(*args):
            return [duplicate], {"provider": "mock"}
        monkeypatch.setattr(verification, "_semantic", semantic)
    if case in {"outage", "malformed", "insufficient", "in_flight"}:
        async def chat(messages, **kwargs):
            if case == "outage":
                raise TimeoutError
            if case == "in_flight":
                # A second candidate arrives after the report snapshot and before the final lock.
                with SessionLocal.begin() as db:
                    row = db.get(CourseApplication, item["id"])
                    db.add(CourseApplication(applicant_id=row.applicant_id, name=row.name, school=row.school,
                                             code=row.code, status="pending_review"))
            value = "{}" if case == "malformed" else json.dumps(
                fake_result(messages, assessment="insufficient" if case == "insufficient" else "consistent"))
            return llm.Reply(value, {"model": llm.GLM_MODEL})
        monkeypatch.setattr(llm, "chat", chat)
    report = run(execution, item).json()
    assert report["state"] == expected
    with SessionLocal() as db:
        row = db.get(CourseApplication, item["id"])
        assert row.course_id is None and row.status == ("returned" if case == "unauthorized" else "pending_review")
        if case == "unauthorized":
            assert not mock_provider and report["execution"]["gap"] == "missing_official"


def test_only_server_marked_initial_review_is_eligible(execution, mock_provider):
    client, roles = execution
    raw = fields("USER")
    normal = submit(client, roles["contributor"], application(client, roles["contributor"], raw)).json()
    assert run(execution, normal).status_code == 404
    raw = fields("ADMIN")
    item = enrolled(execution, raw)
    official(execution, item, raw)
    moved = decide(client, roles["reviewer"], item, "verify", verification="人工核实依据").json()
    assert run(execution, moved).status_code == 403
    assert run(execution, moved, role="admin").json()["state"] == "recommend"
    assert decide(client, roles["admin"], moved, "approve").json()["status"] == "approved"


def test_revoke_suspends_once_and_only_fresh_evidence_allows_manual_restore(execution, mock_provider, monkeypatch):
    client, roles = execution
    raw = fields("REV")
    item = enrolled(execution, raw)
    proofs = [official(execution, item, raw), official(execution, item, raw)]
    report = run(execution, item).json()
    course_id = report["execution"]["course_id"]
    monkeypatch.setattr(verification, "settings", replace(verification.settings, ai_course_auto_execution=False))
    assert revoke(execution, item, proofs[0]).status_code == 200
    with SessionLocal() as db:
        assert db.get(Course, course_id).active
    assert revoke(execution, item, proofs[1]).status_code == 200
    assert revoke(execution, item, proofs[1]).status_code == 200
    with SessionLocal() as db:
        course = db.get(Course, course_id)
        assert not course.active and course.version == 2
        row = db.get(CourseApplication, item["id"])
        assert row.course_id == course_id and row.status == "approved"
        assert len(db.scalars(select(OperationLog).where(
            OperationLog.action == "course_verification.auto_suspend", OperationLog.target_id == str(course_id))).all()) == 1
    status = client.get(root(item) + "/course-verification", headers=roles["admin"]).json()
    assert "已停用" in status["report"]["reason"] and "citations" not in status["report"]
    endpoint = f"/api/admin/courses/{course_id}/visibility"
    payload = {"active": True, "reason": "管理员复核恢复", "version": 2}
    assert client.patch(endpoint, headers=roles["admin"], json=payload).status_code == 409
    official(execution, item, raw, authorized_for_ai=False)
    assert client.patch(endpoint, headers=roles["admin"], json=payload).status_code == 409
    fresh = official(execution, item, raw)
    with SessionLocal() as db:
        assert not db.get(Course, course_id).active
    restored = client.patch(endpoint, headers=roles["admin"], json=payload)
    assert restored.status_code == 200 and restored.json()["active"] and restored.json()["id"] == course_id
    assert revoke(execution, item, fresh).status_code == 200
    with SessionLocal() as db:
        assert not db.get(Course, course_id).active
        assert db.get(CourseApplication, item["id"]).course_id == course_id


def test_failed_commit_rolls_back_course_dependency_and_audit(execution, mock_provider):
    raw = fields("ROLLBACK")
    item = enrolled(execution, raw)
    official(execution, item, raw)

    def rollback(session):
        # The audit writer may flush the admission before this commit hook.
        if session.scalar(select(CourseAutomaticAdmission.id).where(
                CourseAutomaticAdmission.application_id == item["id"])) is not None:
            raise RuntimeError("synthetic commit failure")

    event.listen(SessionLocal, "before_commit", rollback)
    try:
        with pytest.raises(RuntimeError, match="synthetic commit failure"):
            run(execution, item)
    finally:
        event.remove(SessionLocal, "before_commit", rollback)
    with SessionLocal() as db:
        row = db.get(CourseApplication, item["id"])
        assert row.status == "pending_review" and row.course_id is None
        assert db.scalar(select(Course.id).where(Course.code == raw["code"])) is None
        assert db.scalar(select(CourseAutomaticAdmission.id).where(CourseAutomaticAdmission.application_id == row.id)) is None
        assert db.scalar(select(OperationLog.id).where(
            OperationLog.target_id == str(row.id), OperationLog.action == "course_application.auto_approved")) is None
        assert db.scalar(select(CourseVerificationReport.state).where(CourseVerificationReport.application_id == row.id)) == "running"
