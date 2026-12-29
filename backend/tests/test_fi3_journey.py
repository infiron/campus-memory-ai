"""A disposable journey through the real admission, publication and governance paths."""

import json
from dataclasses import replace
from datetime import timedelta

from sqlalchemy import select

from app import main
from app.database import SessionLocal
from app.models import (
    AIPublication, AIWorkflowTask, Course, CourseApplication, EvidenceLink, Experience, Feedback, FeedbackVerificationReport,
    FeedbackGovernanceExecution, SourceRecord, User, utcnow,
)
from app.services import ai_credibility, ai_review, llm, qa_claim_evidence, workflow_queue
from app.services.permission_records import SourceAuthorization, record_permission_basis
from test_ai2_claims import add_source
from test_ai42_mixed import ADVICE, EXAM, EXAM_SOURCES, GRADE, GRADE_SOURCES, PERSONAL, run
from test_ai_credibility import request, route, state
from test_ai_workflow import pilot, process, reply, submit_course, task, workflow, workflow_token
from test_course_execution import revoke
from test_course_verification import fake_result, fields, official


def checked(response, code=200):
    assert response.status_code == code, response.text
    return response.json()


def journey(workflow, monkeypatch, *, governance=True):
    client, roles = workflow
    for module in (main, ai_review):
        monkeypatch.setattr(module, "settings", replace(module.settings, ai_review_shadow=True,
            ai_review_verify_glm=True, ai_review_mixed=True, ai_review_action_mode="synthetic"))
    monkeypatch.setattr(ai_credibility, "settings", replace(ai_credibility.settings,
        ai_review_credibility=True, ai_public_credibility=True))
    monkeypatch.setattr(qa_claim_evidence, "settings", replace(qa_claim_evidence.settings, ai_qa_claim_evidence=True))

    async def transport(profile, payload, timeout):
        result = fake_result(payload["messages"])
        return {"model": profile.model, "choices": [{"message": {"content": json.dumps(result)}}]}

    monkeypatch.setattr(llm, "_request", transport)
    raw = fields("FI3")
    application = submit_course(workflow, raw)
    process()
    assert task("course_application", application["id"]).reason == "authorized_evidence_required"
    proof = official(workflow, application, raw)
    process()
    assert task("course_application", application["id"]).state == "completed", task("course_application", application["id"]).reason
    with SessionLocal() as db:
        approved = db.get(CourseApplication, application["id"])
        course_id = approved.course_id
        assert approved.status == "approved" and db.get(Course, course_id).active

    body = {"course_id": course_id, "term": "2026春", "raw_text": f"{EXAM}。{GRADE}。{PERSONAL}。{ADVICE}。"}
    created = checked(client.post("/api/experiences", headers=roles["contributor"], json=body))
    exp_id = created["experience"]["id"]
    with SessionLocal.begin() as db:
        exp = db.get(Experience, exp_id)
        # Only fixture inputs are seeded. All user decisions run through the normal routes and worker.
        exp.demo_data = True
        admin = db.scalar(select(User).where(User.username == "admin_demo"))
        ids = []
        for index, (text, attrs) in enumerate(EXAM_SOURCES + GRADE_SOURCES):
            sid = add_source(db, exp, f"FI3-{course_id}-{index}", text, course_name=exp.course.name, **attrs)
            record_permission_basis(db, db.get(SourceRecord, sid), SourceAuthorization(
                permission_grantor="合成校方", permission_usage="合成验收",
                permission_reference=f"FI3 proof {index}"), admin, "full_text_allowed")
            ids.append(sid)
    assert checked(client.post(f"/api/experiences/{exp_id}/confirm", headers=roles["contributor"],
                              json={"confirm": True, "publication_authorized": True, "advice": ADVICE}))[
                              "experience"]["ai_review_revision"] == 1
    run()
    flow = (client, SessionLocal, roles)
    view = state(flow, exp_id)
    assert [claim["kind"] for claim in view["claims"]] == ["fact", "fact", "subjective", "advice"]
    first = request(flow, exp_id, view, 1, ids[:2])
    final = request(flow, exp_id, first, 2, ids[2:])
    assert final["score_a"] == 80, final
    with SessionLocal() as db:
        exp = db.get(Experience, exp_id)
        assert exp.status == "published"
        publication = db.scalar(select(AIPublication).where(AIPublication.experience_id == exp_id))
        assert publication and publication.suspended_at is None
        source_id = exp.source.id
    checked(client.post(route(exp_id) + "/activation", headers=roles["reviewer"],
                        json={"report_id": final["report_id"], **final["activation"]}))
    detail = checked(client.get(f"/api/sources/{source_id}"))
    assert detail["score_a"] == 80 and detail["agreement"]["ai_assessment"] == "current"
    scope = {"course_id": course_id, "term": body["term"]}
    search = checked(client.get("/api/search", params=scope | {"q": GRADE}))
    assert next(row["score"] for row in search["results"] if row["id"] == source_id) == detail["score"]
    answer = checked(client.post("/api/qa", headers=roles["reader"], json=scope | {"question": GRADE}))
    citation = next(row for row in answer["citations"] if row["id"] == source_id)
    assert citation["quote"] == GRADE and citation["score"] == detail["score"]
    history_path = f"/api/answers/{answer['answer_id']}"
    history = checked(client.get(history_path, headers=roles["reader"]))
    assert next(row["replay_status"] for row in history["citations"] if row["source_id"] == source_id) == "verified"
    with SessionLocal() as db:
        link = db.get(EvidenceLink, citation["evidence_link_id"])
        assert link.citation_snapshot["validated_claim"]["claim_id"] == 2
    if not governance:
        return {"course_id": course_id, "source_id": source_id, "answer_id": answer["answer_id"]}

    feedback = {"target_type": "source", "target_id": source_id, "category": "irrelevant_citation",
                "description": "请核对合成成绩比例及适用学期",
                "citation": {"answer_id": answer["answer_id"], "evidence_link_id": citation["evidence_link_id"]}}
    assert client.post("/api/feedback", headers=roles["contributor"], json=feedback).status_code == 404

    with SessionLocal.begin() as db:
        exp = db.get(Experience, exp_id)
        add_source(db, exp, f"FI3-opposition-{course_id}", "期末成绩占40%，其余计入平时分", course_name=exp.course.name)

    calls = 0
    async def compare(profile, payload, timeout):
        nonlocal calls
        calls += 1
        passages = [item for claim in json.loads(payload["messages"][-1]["content"])["claims"]
                    for item in claim["passages"]]
        result = {"judgments": [{"passage_id": item["passage_id"], "quote": item["text"],
                                 "stance": "contradicts" if "40%" in item["text"] else "supports"}
                                for item in passages]}
        return {"model": profile.model, "choices": [{"message": {"content": json.dumps(result)}}]}

    monkeypatch.setattr(llm, "_request", compare)
    case = checked(client.post("/api/feedback", headers=roles["reader"], json=feedback))["feedback_id"]

    async def unavailable(profile, payload, timeout):
        raise llm.Unavailable("verification_rate_limited", status=429, code="1305")

    monkeypatch.setattr(llm, "_request", unavailable)
    process()
    pending = task("feedback", case)
    assert pending.state == "queued" and pending.reason == "verification_rate_limited"
    with SessionLocal.begin() as db:
        assert not db.scalar(select(FeedbackGovernanceExecution.id).where(
            FeedbackGovernanceExecution.feedback_id == case))
        db.get(AIWorkflowTask, pending.id).available_at = utcnow()
    lease = workflow_queue._claim()
    assert lease and lease.target == case
    with SessionLocal.begin() as db:
        db.get(AIWorkflowTask, lease.id).lease_until = utcnow() - timedelta(seconds=1)
    monkeypatch.setattr(llm, "_request", compare)
    # Move the provider clock past its cooldown without changing admission policy.
    monkeypatch.setattr(llm, "utcnow", lambda: utcnow() + timedelta(seconds=120))
    process()
    assert task("feedback", case).attempts == 3
    with SessionLocal() as db:
        assert db.get(Feedback, case).status == "needs_more_evidence", [
            (item.state, item.result) for item in db.scalars(select(FeedbackVerificationReport).where(
                FeedbackVerificationReport.feedback_id == case))]
    before = task("feedback", case).report_id
    reply(workflow, case)
    process()
    current = task("feedback", case)
    assert calls == 2 and current.report_id != before
    assert current.reason == "supplement_unchanged"
    with SessionLocal() as db:
        old_report = db.get(FeedbackVerificationReport, before)
        new_report = db.get(FeedbackVerificationReport, current.report_id)
        assert old_report.fingerprint != new_report.fingerprint
        assert old_report.state == new_report.state == "completed"
    admin_view = checked(client.get("/api/ai-workflow/exceptions", headers=roles["admin"]))
    assert any(row["workflow"] == "feedback" and row["target_id"] == case for row in admin_view["exceptions"])
    checked(client.put(f"/api/sources/{ids[2]}/permission", headers=roles["admin"],
                       json={"permission":"link_only", "reason":"撤回 FI-3 合成证据正文授权"}))
    assert client.get(f"/api/sources/{source_id}").status_code == 404
    assert all(row["id"] != source_id for row in checked(client.get("/api/search", params=scope))["results"])
    fresh_answer = checked(client.post("/api/qa", headers=roles["reader"], json=scope | {"question": GRADE}))
    assert all(row["id"] not in {source_id, ids[2]} for row in fresh_answer["citations"])
    ranking = checked(client.get("/api/credibility", params={"course_id": course_id}))
    assert all(row["source_id"] != source_id for row in ranking["results"])
    assert checked(client.get(history_path, headers=roles["reader"]))["evidence_unavailable"]

    checked(revoke(workflow, application, proof))
    with SessionLocal() as db:
        version = db.get(Course, course_id).version
    restore_path = f"/api/admin/courses/{course_id}/visibility"
    restore = {"active":True, "version":version, "reason":"独立核查新的合成官方资料"}
    assert client.patch(restore_path, headers=roles["admin"], json=restore).status_code == 409
    appeals = checked(client.get("/api/ai-workflow/appeals", headers=roles["contributor"]))
    decision = next(item for item in appeals["decisions"]
                    if item["workflow"] == "course_application" and item["target_id"] == application["id"])
    appeal = {"decision_id":decision["id"], "reason":"请复查合成课程的新官方材料"}
    assert client.post("/api/ai-workflow/appeals", headers=roles["reader"], json=appeal).status_code == 404
    accepted = checked(client.post("/api/ai-workflow/appeals", headers=roles["contributor"], json=appeal), 201)
    assert checked(client.post("/api/ai-workflow/appeals", headers=roles["contributor"], json=appeal), 201)["id"] == accepted["id"]
    outcome = {"outcome":"restoration_review", "reason":"须核查新的合成授权材料"}
    url = f"/api/ai-workflow/appeals/{accepted['id']}"
    assert client.patch(url, headers=roles["reviewer"], json=outcome).status_code == 403
    checked(client.patch(url, headers=roles["admin"], json=outcome))
    assert client.patch(restore_path, headers=roles["admin"], json=restore).status_code == 409
    official(workflow, application, raw)
    assert checked(client.patch(restore_path, headers=roles["admin"], json=restore))["active"]
    assert client.get(f"/api/sources/{source_id}").status_code == 404
    return {"course_id": course_id, "source_id": source_id, "answer_id": answer["answer_id"],
            "feedback_id": case, "appeal_id": accepted["id"]}


def test_connected_admission_credibility_answer_and_governance(workflow, monkeypatch):
    journey(workflow, monkeypatch)
