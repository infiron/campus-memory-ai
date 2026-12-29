

from app.audit_privacy import audit_details
from app.database import SessionLocal
from app.models import OperationLog

from test_score_replay import RULE_PATH, activate, score_rules


def test_scoring_versions_are_safe_and_preserve_stored_history(client, tokens, score_rules):
    admin, reviewer = tokens("super_admin_demo"), tokens("reviewer_demo")
    old = client.get(RULE_PATH, headers=admin).json()["version"]
    result = activate(client, admin, old)
    assert result.status_code == 200
    new = result.json()["version"]
    logs = client.get("/api/admin/logs", headers=admin, params={"target_type": "system_setting"})
    row = next(r for r in logs.json()["operation_logs"] if r["action"] == "scoring_config.update")
    assert (row["details"]["old_version"], row["details"]["new_version"]) == (old, new)
    assert client.get("/api/admin/logs", headers=reviewer).status_code == 403
    with SessionLocal() as db:
        stored = db.get(OperationLog, row["id"]).details
        assert (stored["old_version"], stored["new_version"]) == (old, new)
    assert audit_details("scoring_config.update", {"old_version": "V1.0", "new_version": "secret@example.org"}) == {
        "old_version": "V1.0"
    }


