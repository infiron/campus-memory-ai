from app.database import SessionLocal
from app.audit_privacy import audit_details
from app.models import OperationLog, ReviewLog
from test_course_management import course_fields


def test_previous_feedback_status_is_limited_to_known_states():
    assert audit_details("feedback.supplement", {
        "status": "pending", "previous_status": "needs_more_evidence", "description": "private text",
    }) == {"status": "pending", "previous_status": "needs_more_evidence"}
    assert audit_details("feedback.supplement", {"previous_status": "private@example.org"}) == {}


def test_general_audit_redacts_new_and_legacy_decisions(client, tokens):
    owner, reviewer, admin = (tokens(role) for role in ("contributor_demo", "reviewer_demo", "admin_demo"))
    mark = "API key: SYNTHETIC_AUDIT_PRIVACY_ONLY"
    course = client.get("/api/courses").json()[0]
    created = client.post("/api/experiences", headers=owner, json={"course_id": course["id"], "term": "2026秋",
        "raw_text": "合成审核材料，仅供审计隐私验收。"}).json()["experience"]["id"]
    assert client.post(f"/api/experiences/{created}/confirm", headers=owner,
                       json={"confirm": True, "publication_authorized": True}).status_code == 200
    assert client.post(f"/api/experiences/{created}/review", headers=reviewer,
                       json={"action": "reject", "reason": mark}).status_code == 200
    response = client.get("/api/admin/logs", headers=admin, params={"target_type": "experience", "target_id": created}).json()
    assert mark not in str(response)
    event = next(row for row in response["operation_logs"] if row["action"] == "experience.reject")
    assert event["actor_id"] and event["created_at"] and event["result"] == "success"
    assert client.get(f"/api/admin/logs/{event['id']}/domain-history", headers=admin).json()["details"]["reason"] == mark
    assert client.get(f"/api/admin/logs/{event['id']}/domain-history", headers=owner).status_code == 403
    registered = client.post("/api/admin/courses", headers=admin,
        json=course_fields("合成审计隐私课程", "合成审计隐私学校", "AUDIT-D6A10") | {"reason": mark})
    assert registered.status_code == 201
    course_id = registered.json()["id"]
    logs = client.get("/api/admin/logs", headers=admin, params={"target_type": "course", "target_id": course_id}).json()
    assert mark not in str(logs)
    assert client.get(f"/api/admin/courses/{course_id}/history", headers=admin).json()[0]["details"]["reason"] == mark
    assert client.get(f"/api/admin/courses/{course_id}/history", headers=reviewer).status_code == 403
    with SessionLocal() as db:
        db.add(OperationLog(actor_id=1, action="source.claim_review", target_type="source", target_id="999999",
                            result="success", details={"claim_review": {"scope": "term_specific", "basis": mark}, "reason": mark}))
        db.add(ReviewLog(reviewer_id=1, experience_id=int(created), action="reject", reason=mark))
        db.commit()
    legacy = client.get("/api/admin/logs", headers=admin, params={"target_type": "source", "target_id": "999999"}).json()
    assert legacy["operation_logs"][0]["details"] == {"claim_review": {"scope": "term_specific"}}
    assert mark not in str(client.get("/api/admin/logs", headers=admin, params={"target_type": "experience", "target_id": created}).json())
    assert client.get("/api/admin/logs", headers=owner).status_code == 403

def test_structured_audit_fields_reject_untrusted_values_and_stay_in_family():
    private = "private@example.org"
    assert audit_details("workflow_appeal.resolve", {"workflow": private, "outcome": 1, "reason": private}) == {}
    assert audit_details("ai_review.completed", {"policy_version": "shadow-v99"}) == {}
    assert audit_details("ai_credibility.activate", {
        "source_id": True, "confirmation_ids": [1, True], "rule_version": private,
    }) == {}
    assert audit_details("ai_workflow.claimed", {
        "actor_type": "system", "policy": "synthetic-workflow-v1", "state": "running", "reason": private,
    }) == {"actor_type": "system", "policy": "synthetic-workflow-v1", "state": "running"}
    assert audit_details("feedback_governance.suspend", {
        "receipt_id": 1, "affected_type": "experience", "affected_id": 2, "policy": "feedback-governance-v1",
    }) == {"receipt_id": 1, "affected_type": "experience", "affected_id": 2, "policy": "feedback-governance-v1"}
    assert audit_details("feedback_governance.request_evidence", {
        "receipt_id": 0, "affected_type": private, "affected_id": "2", "policy": private,
    }) == {}
    assert audit_details("feedback.handle", {"actor_type": "human", "receipt_id": 1, "policy": "feedback-governance-v1"}) == {}
