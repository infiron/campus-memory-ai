from test_feedback_verification import pilot
from test_feedback_governance import execution, test_atomic_request_deduplicates_concurrent_runs_and_replies as exercise
from test_phase6a_d18_probe import compare_event


def test_governance_projection_keeps_receipt(execution, monkeypatch):
    exercise(execution, monkeypatch)
    client, roles = execution
    compare_event(client, roles["admin"], "feedback_governance.request_evidence",
                  ("actor_type", "policy", "receipt_id", "report_id", "affected_type", "affected_id"))

def test_governance_suspension_projection_keeps_receipt(execution, monkeypatch):
    from test_feedback_governance import test_independent_dependency_failure_suspends_and_requires_admin_restore

    test_independent_dependency_failure_suspends_and_requires_admin_restore(execution, monkeypatch)
    client, roles = execution
    compare_event(client, roles["admin"], "feedback_governance.suspend",
                  ("actor_type", "policy", "receipt_id", "report_id", "affected_type", "affected_id"))
