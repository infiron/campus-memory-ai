from hashlib import sha256
import json
import re
from typing import Annotated

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from ..audit_privacy import domain_details
from ..models import AnswerRecord, EvidenceLink, Experience, Feedback, FeedbackCitationContext, OperationLog, SourceRecord, SystemSetting, utcnow
from .ai_review import _source_version
from .source_policy import VISIBLE_PERMISSIONS, ai_evidence_filters, public_source_filters


LEGACY_CONTEXT_MARKER = "\n\n--- CAMPUS_CITATION_REPORT_CONTEXT_V1 ---\n"
TARGET_UNAVAILABLE = "反馈目标不存在或不可访问"
FeedbackID = Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]


class CitationReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer_id: FeedbackID
    evidence_link_id: FeedbackID


def citation_snapshot(source: SourceRecord, excerpt: str) -> dict:
    original = source.content_excerpt
    start = original.find(excerpt) if excerpt else -1
    span = {"start": start, "end": start + len(excerpt)} if start >= 0 and original.find(excerpt, start + 1) < 0 else None
    return {
        "source_version": _source_version(source),
        "source_course_id": source.course_id,
        "source_term": source.term if re.fullmatch(r"20[0-9]{2}[春夏秋冬]", source.term) else None,
        "source_excerpt_span": span,
    }


def verified_citation(db: Session, user_id: int, reference: CitationReference, source_id: int) -> FeedbackCitationContext:
    row = db.execute(select(AnswerRecord, EvidenceLink)
                     .join(EvidenceLink, EvidenceLink.answer_id == AnswerRecord.id)
                     .join(SourceRecord, SourceRecord.id == EvidenceLink.source_id)
                     .where(AnswerRecord.id == reference.answer_id, AnswerRecord.user_id == user_id,
                            AnswerRecord.deleted_at.is_(None), EvidenceLink.id == reference.evidence_link_id,
                            EvidenceLink.source_id == source_id)).one_or_none()
    if row is None:
        raise HTTPException(404, TARGET_UNAVAILABLE)
    answer, link = row
    position = db.scalar(select(func.count(EvidenceLink.id)).where(
        EvidenceLink.answer_id == answer.id, EvidenceLink.id <= link.id))
    return FeedbackCitationContext(
        answer_id=answer.id, evidence_link_id=link.id,
        snapshot={"citation_no": position, "requested_course_id": answer.course_id,
                  "requested_term": answer.term, "source_version": None, "source_course_id": None,
                  "source_term": None, **(link.citation_snapshot or {})},
    )


def feedback_digest(target_type: str, target_id: int, category: str, description: str,
                    reference: CitationReference | None, request_id: str | None) -> str | None:
    if reference is None and request_id is None:
        return None
    identity = reference.model_dump() if reference is not None else request_id
    payload = [target_type, target_id, category, description, identity]
    return sha256(json.dumps(payload, ensure_ascii=False).encode("utf-8")).hexdigest()


def current_feedback_citation(db: Session, feedback: Feedback, context: FeedbackCitationContext,
                              source: SourceRecord | None) -> bool:
    if source is None or context.answer_id is None or context.evidence_link_id is None:
        return False
    version = context.snapshot.get("source_version")
    from .qa_claim_evidence import historical_quote_current

    link = db.scalar(select(EvidenceLink).join(AnswerRecord, EvidenceLink.answer_id == AnswerRecord.id)
                     .join(SourceRecord, SourceRecord.id == EvidenceLink.source_id).where(
        AnswerRecord.id == context.answer_id, AnswerRecord.user_id == feedback.user_id,
        AnswerRecord.deleted_at.is_(None), EvidenceLink.id == context.evidence_link_id,
        EvidenceLink.source_id == feedback.target_id, AnswerRecord.created_at >= SourceRecord.updated_at,
        *ai_evidence_filters(),
    ))
    return (link is not None and (version is None or version == _source_version(source))
            and historical_quote_current(db, link))


def citation_feedback_view(db: Session, feedback: Feedback, context: FeedbackCitationContext,
                           source: SourceRecord | None, user_id: int) -> dict:
    if context.answer_id is None:
        return {"state": "detached"}
    current = current_feedback_citation(db, feedback, context, source)
    result = {"state": "current" if current else "unavailable", **{
        key: value for key, value in context.snapshot.items() if key not in {"validated_claim", "fi2"}
    }}
    # The reviewers see scope metadata, while the owner retains access to their own citation references.
    if feedback.user_id == user_id:
        result.update(answer_id=context.answer_id, evidence_link_id=context.evidence_link_id)
    if not current:
        result.pop("source_excerpt_span", None)
    return result


def self_review(db: Session, feedback: Feedback, actor_id: int) -> bool:
    if feedback.user_id == actor_id:
        return True
    if feedback.target_type == "experience":
        experience = db.get(Experience, feedback.target_id)
    elif feedback.target_type == "source":
        source = db.get(SourceRecord, feedback.target_id)
        experience = source.experience if source else None
    else:
        experience = None
    return experience is not None and experience.submitter_id == actor_id


def needs_resolution(feedback: Feedback, status: str) -> bool:
    return status in {"updated", "withdrawn"}


def resolution_records(db: Session, feedback: Feedback, status: str, log_id: int | None = None) -> list[OperationLog]:
    if not needs_resolution(feedback, status) or feedback.target_type not in {"experience", "source"}:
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
    elif source.status != "withdrawn" and source.permission not in {"prohibited", "link_only"} and not (
            source.url and source.link_status == "invalid"):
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
        if row.actor_id is None:
            continue
        if row.action.startswith("source.") and (source is None or row.target_type != "source"
                                                  or row.target_id != str(source.id)):
            continue
        if row.action.startswith("experience.") and (experience is None or row.target_type != "experience"
                                                      or row.target_id != str(experience.id)):
            continue
        if details.get("source_version") and (not source or details["source_version"] != _source_version(source)):
            continue
        if row.action.startswith("experience.") and experience.updated_at > row.created_at:
            continue
        if row.action == "experience.unpublish" and experience.status != "withdrawn":
            continue
        if row.action == "source.permission.update":
            if ("old_permission" not in details or "new_permission" not in details) and details.get("_domain_ref"):
                historical = domain_details(db, row)
                if not isinstance(historical, dict) or historical.get("source_version") != _source_version(source):
                    continue
                old_permission = historical.get("old_permission")
                new_permission = historical.get("new_permission")
                if not all(isinstance(value, str) and value in (*VISIBLE_PERMISSIONS, "pending", "prohibited")
                           for value in (old_permission, new_permission)):
                    continue
                details = historical
            new_permission = details.get("new_permission")
            if status == "withdrawn":
                if (new_permission != source.permission or new_permission not in {"prohibited", "link_only"}
                        or new_permission == details.get("old_permission")):
                    continue
            elif new_permission != source.permission or new_permission not in VISIBLE_PERMISSIONS or (
                new_permission == details.get("old_permission") and details.get("content_changed") is not True
            ):
                continue
        elif row.action == "source.link_status.update":
            new_status = details.get("new_status")
            if status == "withdrawn":
                if new_status != "invalid" or source.link_status != "invalid":
                    continue
            elif (new_status != source.link_status or new_status not in {"unchecked", "verified"}
                  or new_status == details.get("old_status")):
                continue
        matches.append(row)
        if len(matches) == 30:
            break
    return matches


FEEDBACK_HANDLE_ACTION = "feedback.handle"
FEEDBACK_SUPPLEMENT_ACTION = "feedback.supplement"
FEEDBACK_REOPEN_ACTION = "feedback.reopen"
_PRIVATE_FEEDBACK_TEXT = {
    FEEDBACK_SUPPLEMENT_ACTION: ("feedback_supplement_description:", "description"),
    FEEDBACK_HANDLE_ACTION: ("feedback_handling_note:", "note"),
    FEEDBACK_REOPEN_ACTION: ("feedback_reopening_note:", "note"),
}


def record_private_feedback_text(db: Session, operation: OperationLog, text: str) -> None:
    prefix, field = _PRIVATE_FEEDBACK_TEXT[operation.action]
    db.flush()
    # Keep case-history text separate from general audit details without a schema change.
    db.add(SystemSetting(key=f"{prefix}{operation.id}", value={field: text}, updated_by=operation.actor_id))


def operation_audit_details(row: OperationLog) -> dict:
    if row.action not in _PRIVATE_FEEDBACK_TEXT:
        return row.details
    details = row.details if isinstance(row.details, dict) else {}
    if row.action == FEEDBACK_REOPEN_ACTION:
        return {key: details[key] for key in ("status", "previous_status", "decision_id", "proof_id", "appeal_id",
                "evidence_source_id", "evidence_version") if key in details}
    if row.action == FEEDBACK_SUPPLEMENT_ACTION:
        return {key: details[key] for key in ("status", "previous_status", "requested_at") if key in details}
    result = {}
    if details.get("status") in ("maintained", "updated", "disputed", "withdrawn", "needs_more_evidence"):
        result["status"] = details["status"]
    if "resolution_log_id" in details and (details["resolution_log_id"] is None or type(details["resolution_log_id"]) is int):
        result["resolution_log_id"] = details["resolution_log_id"]
    if details.get("actor_type") == "system":
        result["actor_type"] = "system"
    if details.get("policy") == "feedback-governance-v1":
        result["policy"] = details["policy"]
    if type(details.get("report_id")) is int:
        result["report_id"] = details["report_id"]
    dispute = details.get("dispute")
    if isinstance(dispute, dict):
        safe = {key: dispute[key] for key in ("proof_id", "source_id", "previous_decision_id")
                if key in dispute and (dispute[key] is None or type(dispute[key]) is int)}
        for key, allowed in (("category", ("factual_conflict", "applicability", "provenance")),
                             ("next_action", ("request_review", "retain_warning")), ("basis", ("unavailable",))):
            if dispute.get(key) in allowed:
                safe[key] = dispute[key]
        version = dispute.get("source_version")
        if isinstance(version, str) and re.fullmatch(r"[0-9a-f]{64}", version):
            safe["source_version"] = version
        result["dispute"] = safe
    return result


def _feedback_texts(db: Session, rows: list[OperationLog]) -> dict[int, str]:
    texts = {}
    keys = {}
    for row in rows:
        if row.action in _PRIVATE_FEEDBACK_TEXT:
            prefix, field = _PRIVATE_FEEDBACK_TEXT[row.action]
            keys[f"{prefix}{row.id}"] = (row.id, field)
            details = row.details if isinstance(row.details, dict) else {}
            texts[row.id] = details.get(field, "")
    if keys:
        for key, value in db.execute(select(SystemSetting.key, SystemSetting.value).where(SystemSetting.key.in_(keys))):
            row_id, field = keys[key]
            texts[row_id] = value[field]
    return texts

def feedback_events(feedback_id: int):
    return select(OperationLog).where(
        OperationLog.target_type == "feedback",
        OperationLog.target_id == str(feedback_id),
        OperationLog.result == "success",
    )


def feedback_cycle(db: Session, feedback_id: int) -> int:
    return db.scalar(feedback_events(feedback_id).with_only_columns(func.max(OperationLog.id)).where(
        OperationLog.action == FEEDBACK_SUPPLEMENT_ACTION)) or 0


def record_handling(db: Session, feedback: Feedback, *, status: str, note: str,
                    actor_id: int | None, resolution_id: int | None = None, details: dict | None = None) -> bool:
    saved = db.execute(update(Feedback).where(
        Feedback.id == feedback.id, Feedback.status == feedback.status, Feedback.handled_at == feedback.handled_at,
    ).values(status=status, handling_note=note, handled_by=actor_id, handled_at=utcnow(), resolution_log_id=resolution_id))
    if saved.rowcount != 1:
        return False
    operation = OperationLog(actor_id=actor_id, action=FEEDBACK_HANDLE_ACTION, target_type="feedback",
                             target_id=str(feedback.id), result="success")
    operation.details = {"status": status, "resolution_log_id": resolution_id, **(details or {})}
    operation.details = operation_audit_details(operation)
    db.add(operation)
    record_private_feedback_text(db, operation, note)
    return True


def feedback_history(db: Session, feedback: Feedback) -> list[dict]:
    statement = feedback_events(feedback.id).where(
        OperationLog.action.in_([FEEDBACK_HANDLE_ACTION, FEEDBACK_SUPPLEMENT_ACTION, FEEDBACK_REOPEN_ACTION])
    ).order_by(OperationLog.created_at, OperationLog.id)
    rows = list(db.scalars(statement))
    texts = _feedback_texts(db, rows)
    results = []
    for row in rows:
        is_review = row.action == FEEDBACK_HANDLE_ACTION
        details = row.details or {}
        reopened = row.action == FEEDBACK_REOPEN_ACTION
        results.append({
            "type": "review" if is_review else "reopen" if reopened else "supplement",
            "status": details.get("status"),
            **({"actor_type": "system"} if row.actor_id is None else
               {"actor_type": "staff"} if reopened or details.get("dispute") else {}),
            "description": texts[row.id],
            **({"dispute_status": details["dispute"]["next_action"]} if details.get("dispute") else {}),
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
    rows = list(db.scalars(feedback_events(feedback_id).where(
        OperationLog.action == FEEDBACK_SUPPLEMENT_ACTION,
        OperationLog.details["requested_at"].as_string() == requested_at,
    )))
    return description in _feedback_texts(db, rows).values()
