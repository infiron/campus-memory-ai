"""Public administrative audit projection. Free text belongs in domain history."""
import re
from uuid import uuid4

from sqlalchemy import select
from .models import OperationLog, SystemSetting
from .services.scoring import RULE_VERSION_PATTERN


def words(value):
    return set(value.split())


FIELDS = {
    "experience": "publication_authorized_at publication_statement_version request_id unresolved_conflict major_course_change governance_restoration experience_date",
    "source.register": "source_type permission status course_id duplicate_of_id permission_record claim_review quality_review",
    "source.claim_review": "previous claim_review quality_review previous_quality_review claim_group unresolved_conflict",
    "source.permission.update": "old_permission new_permission old_source_status new_source_status content_changed previous_permission_record permission_record invalidated_claim_review previous_quality_review quality_review source_version",
    "source.link_status.update": "old_status new_status restoration source_version",
    "course": "application_id previous new report_id evidence_ids policy",
    "course_application": "before after course_id verification_report_id course_verification_exception report_id policy",
    "course_verification": "evidence_id authorized_for_ai application_id report_id previous new initiated_by state execution",
    "user": "roles old_roles new_roles status old_status new_status old_active new_active must_change_password",
    "user.roles.normalize": "actor_type changed_count",
    "user.roles.reverse": "actor_type changed_count",
    "scoring_config": "old_weights old_version new_weights new_version",
    "feedback": "status previous_status requested_at resolution_log_id actor_type policy report_id dispute decision_id proof_id source_id answer_id original_id replacement_id",
    "feedback_governance": "actor_type report_id decision_id proof_id source_id status",
    "maintenance": "candidate decision",
    "ai_review": "job_id revision attempts",
    "ai4": "policy revision report_id",
    "ai_credibility": "review_id report_id claim_id policy_version revision_id",
    "ai_workflow": "task_id initiated_by attempts workflow target_id revision",
    "workflow_appeal": "decision_id target_id status",
}
NESTED = words("previous new claim_review previous_claim_review invalidated_claim_review quality_review previous_quality_review previous_permission_record permission_record restoration dispute candidate execution old_weights new_weights")
KEYS = words("id active version scope origin original_source_id reviewed_by reviewed_at verified_by verified_at source_id proof_id previous_decision_id category next_action source_version permission evidence_id report_id application_id status type source_ids decision_id action executed mode confirm_reviewed basis_action previous_permission_record permission_record course_id experience_id")
ENUMS = {
    "scope": words("term_specific general_advice"), "origin": words("independent shared unverified"),
    "category": words("factual_conflict applicability provenance"), "next_action": words("request_review retain_warning"),
    "status": words("draft pending pending_review pending_admin approved returned rejected published withdrawn active inactive maintained updated disputed needs_more_evidence"),
    "permission": words("full_text_allowed link_only pending prohibited"),
    "old_permission": words("full_text_allowed abstract_allowed link_only pending prohibited"),
    "new_permission": words("full_text_allowed abstract_allowed link_only pending prohibited"),
    "old_status": words("verified unchecked invalid active pending withdrawn"), "new_status": words("verified unchecked invalid active pending withdrawn"),
    "old_source_status": words("active pending withdrawn"), "new_source_status": words("active pending withdrawn"),
    "before": words("draft pending pending_review pending_admin returned rejected approved"),
    "after": words("draft pending pending_review pending_admin returned rejected approved"),
    "actor_type": {"system"}, "decision": words("maintained needs_more_evidence follow_up"),
    "basis_action": words("reuse replace"),
}
ENUMS["previous_status"] = ENUMS["status"]
DATE_KEYS = words("publication_authorized_at requested_at experience_date reviewed_at verified_at")


def _value(key, value, depth=0):
    if value is None or type(value) in (int, float, bool):
        return value
    if isinstance(value, str):
        if value in ENUMS.get(key, ()):
            return value
        if key in {"old_version", "new_version"} and re.fullmatch(RULE_VERSION_PATTERN, value):
            return value
        if key in DATE_KEYS and re.fullmatch(r"\d{4}-\d\d-\d\d(?:T[\d:.+Z-]+)?", value):
            return value
        if key == "source_version" and re.fullmatch(r"[0-9a-f]{64}", value):
            return value
    if isinstance(value, dict) and key in NESTED and depth < 3:
        return {k: clean for k, v in value.items() if k in KEYS
                and (clean := _value(k, v, depth + 1)) is not _OMIT}
    if key in {"evidence_ids", "source_ids"} and isinstance(value, list) and all(type(v) is int for v in value):
        return value
    if key in {"roles", "old_roles", "new_roles"} and isinstance(value, list) and all(
        isinstance(v, str) and v in {"reader", "contributor", "ordinary_user", "reviewer", "admin", "super_admin"}
        for v in value
    ):
        return value
    if key in {"old_weights", "new_weights"} and isinstance(value, dict):
        return {k: v for k, v in value.items() if k in {"A", "S", "T", "D"} and type(v) in (int, float)}
    return _OMIT


_OMIT = object()


STRUCTURED_FIELDS = {
    "course_application.auto_approved": {"actor_type": {"system"}},
    "course_application.auto_returned": {
        "actor_type": {"system"},
        "gap": words("missing_code missing_official missing_official_code"),
    },
    "workflow_appeal": {
        "workflow": words("experience course_application feedback"),
        "outcome": words("upheld revalidation_needed restoration_review"),
    },
    "ai_review": {"policy_version": words("shadow-v1 shadow-v2 shadow-v3 shadow-v4.2")},
    "ai_credibility.activate": {"source_id": None, "confirmation_ids": None, "rule_version": None},
    "ai_workflow": {
        "actor_type": words("human system"),
        "policy": {"synthetic-workflow-v1"},
        "state": words("queued running held stale completed"),
    },
    "feedback_governance": {
        "receipt_id": None, "affected_id": None, "affected_type": words("source experience"),
        "policy": {"feedback-governance-v1"},
    },
}


def _structured_value(key, value, choices):
    if choices is not None:
        return isinstance(value, str) and value in choices
    if key == "rule_version":
        return isinstance(value, str) and re.fullmatch(RULE_VERSION_PATTERN, value)
    if key == "confirmation_ids":
        return isinstance(value, list) and 1 <= len(value) <= 24 and all(type(v) is int and v > 0 for v in value)
    return type(value) is int and value > 0


def audit_details(action, details):
    if not isinstance(details, dict):
        return {}
    family = action if action in FIELDS else action.rsplit(".", 1)[0]
    if family not in FIELDS:
        family = action.split(".", 1)[0]
    allowed = words(FIELDS.get(family, ""))
    if family == "ai4":
        details = {k: v for k, v in details.items()
                   if (k != "report_id" or type(v) is int and v > 0)
                   and (k != "policy" or v in ("synthetic-decision-v1", "synthetic-mixed-decision-v1"))}
        result = {k: clean for k, v in details.items() if k in allowed and k != "policy"
                  and (clean := _value(k, v)) is not _OMIT}
        if "policy" in details:
            result["policy"] = details["policy"]
        return result
    structured = STRUCTURED_FIELDS.get(action, STRUCTURED_FIELDS.get(family, {}))
    return {
        k: clean for k, v in details.items() if k in allowed and k not in structured
        and (clean := _value(k, v)) is not _OMIT
    } | {k: v for k, v in details.items() if k in structured and _structured_value(k, v, structured[k])}


def record_domain_details(db, operation, details):
    # Keep decision context available to its authorized history without putting it in the general log.
    reference = uuid4().hex
    operation.details = audit_details(operation.action, details) | {"_domain_ref": reference}
    db.add(SystemSetting(key=f"audit_domain_details:{reference}", value=details, updated_by=operation.actor_id))
    db.flush()


def domain_details(db, operation):
    reference = (operation.details or {}).get("_domain_ref")
    value = db.scalar(select(SystemSetting.value).where(SystemSetting.key == f"audit_domain_details:{reference}")) if reference else None
    return value if value is not None else operation.details
