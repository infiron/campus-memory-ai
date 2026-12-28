from test_feedback_verification import pilot
from test_ai_workflow import workflow, test_course_intake_waits_for_authorized_evidence_then_approves as exercise_workflow
from test_phase6a_d18_probe import compare_event


def test_workflow_task_projection_keeps_policy(workflow, monkeypatch):
    exercise_workflow(workflow, monkeypatch, suffix="D18-PROJECTION")
    client, roles = workflow
    compare_event(client, roles["admin"], "ai_workflow.queued", ("task_id", "initiated_by", "actor_type", "policy", "state"))
    for event in ("claimed", "held", "completed"):
        compare_event(client, roles["admin"], f"ai_workflow.{event}", ("task_id", "initiated_by", "actor_type", "policy", "state"))
