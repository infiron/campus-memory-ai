from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from ..models import Experience, Feedback, OperationLog, SourceRecord
from .source_policy import VISIBLE_PERMISSIONS, public_source_filters


def needs_resolution(feedback: Feedback, status: str) -> bool:
    return feedback.target_type in {"experience", "source"} and status in {"updated", "withdrawn"}


def resolution_records(db: Session, feedback: Feedback, status: str, log_id: int | None = None) -> list[OperationLog]:
    if not needs_resolution(feedback, status):
        return []
    if feedback.target_type == "experience":
        experience = db.get(Experience, feedback.target_id)
        if not experience:
            return []
        source = experience.source
    else:
        source = db.get(SourceRecord, feedback.target_id)
        if not source:
            return []
        experience = source.experience

    if status == "updated":
        if not source or not db.scalar(select(SourceRecord.id).where(
            SourceRecord.id == source.id, *public_source_filters()
        )):
            return []
    elif feedback.target_type == "experience":
        if experience.status != "withdrawn":
            return []
    elif source.status != "withdrawn" and not (source.url and source.link_status == "invalid"):
        return []

    targets = []
    if experience:
        targets.append(and_(OperationLog.target_type == "experience", OperationLog.target_id == str(experience.id)))
    if source:
        targets.append(and_(OperationLog.target_type == "source", OperationLog.target_id == str(source.id)))
    if status == "updated":
        actions = ["experience.approve", "source.permission.update", "source.link_status.update"]
    elif feedback.target_type == "experience":
        actions = ["experience.unpublish"]
    else:
        actions = ["experience.unpublish", "source.permission.update", "source.link_status.update"]
    statement = select(OperationLog).where(
        or_(*targets), OperationLog.result == "success", OperationLog.created_at >= feedback.created_at,
        OperationLog.action.in_(actions),
    )
    if log_id is not None:
        statement = statement.where(OperationLog.id == log_id)

    matches = []
    for row in db.scalars(statement.order_by(OperationLog.created_at.desc(), OperationLog.id.desc())):
        details = row.details or {}
        if row.action == "experience.unpublish" and experience.status != "withdrawn":
            continue
        if row.action == "source.permission.update":
            new_permission = details.get("new_permission")
            if status == "withdrawn":
                if new_permission != "prohibited" or source.permission != "prohibited":
                    continue
            elif new_permission not in VISIBLE_PERMISSIONS or (
                new_permission == details.get("old_permission") and details.get("content_changed") is not True
            ):
                continue
        elif row.action == "source.link_status.update":
            new_status = details.get("new_status")
            if status == "withdrawn":
                if new_status != "invalid" or source.link_status != "invalid":
                    continue
            elif new_status not in {"unchecked", "verified"} or new_status == details.get("old_status"):
                continue
        matches.append(row)
        if len(matches) == 30:
            break
    return matches


FEEDBACK_HANDLE_ACTION = "feedback.handle"
FEEDBACK_SUPPLEMENT_ACTION = "feedback.supplement"


def feedback_events(feedback_id: int):
    return select(OperationLog).where(
        OperationLog.target_type == "feedback",
        OperationLog.target_id == str(feedback_id),
        OperationLog.result == "success",
    )


def feedback_history(db: Session, feedback: Feedback) -> list[dict]:
    statement = feedback_events(feedback.id).where(
        OperationLog.action.in_([FEEDBACK_HANDLE_ACTION, FEEDBACK_SUPPLEMENT_ACTION])
    ).order_by(OperationLog.created_at, OperationLog.id)
    results = []
    for row in db.scalars(statement):
        is_review = row.action == FEEDBACK_HANDLE_ACTION
        details = row.details or {}
        results.append({
            "type": "review" if is_review else "supplement",
            "status": details.get("status"),
            "description": details.get("note" if is_review else "description", ""),
            "created_at": row.created_at.isoformat(),
        })
    if feedback.handling_note and not any(entry["type"] == "review" for entry in results):
        results.insert(0, {
            "type": "review",
            "status": "needs_more_evidence" if feedback.status == "pending" else feedback.status,
            "description": feedback.handling_note,
            "created_at": feedback.handled_at.isoformat() if feedback.handled_at else None,
        })
    return results


def matching_supplement(db: Session, feedback_id: int, requested_at: str | None, description: str) -> bool:
    return db.scalar(feedback_events(feedback_id).with_only_columns(OperationLog.id).where(
        OperationLog.action == FEEDBACK_SUPPLEMENT_ACTION,
        OperationLog.details["requested_at"].as_string() == requested_at,
        OperationLog.details["description"].as_string() == description,
    ).limit(1)) is not None
