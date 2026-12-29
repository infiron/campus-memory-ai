"""Manual feedback proof and audited reopening using the existing case ledger."""
from typing import Literal
from types import SimpleNamespace

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update

from ..models import AnswerRecord, Feedback, FeedbackCitationContext, OperationLog, SourceRecord, WorkflowAppeal
from .ai_review import _source_version
from .ai_review_claims import canonical_term
from .permission_records import current_permission_evidence
from .feedback import (
    FEEDBACK_HANDLE_ACTION, FEEDBACK_REOPEN_ACTION, FeedbackID, feedback_events, resolution_records,
    _feedback_texts, record_private_feedback_text,
)
from .input_policy import privacy_warnings
from .source_policy import ai_evidence_filters
from .qa_claim_evidence import historical_quote_current

CORRECTION = "feedback.answer_correction"
OPEN = {"pending", "needs_more_evidence"}


class Replacement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer_id: FeedbackID


class Dispute(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Literal["factual_conflict", "applicability", "provenance"]
    next_action: Literal["request_review", "retain_warning"]
    source_id: FeedbackID | None = None
    proof_id: FeedbackID | None = None


class Reopening(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    decision_id: FeedbackID
    reason: str = Field(min_length=5, max_length=1000)
    appeal_id: FeedbackID | None = None
    proof_id: FeedbackID | None = None
    evidence_source_id: FeedbackID | None = None


def latest_event(db, case, *actions):
    return db.scalar(feedback_events(case.id).where(OperationLog.action.in_(actions))
                     .order_by(OperationLog.id.desc()).limit(1))


def original_answer(db, case):
    context = db.get(FeedbackCitationContext, case.id)
    original_id = case.target_id if case.target_type == "answer" else (
        context.answer_id if context and context.evidence_link_id else None)
    if original_id is None:
        return None
    return db.scalar(select(AnswerRecord).where(AnswerRecord.id == original_id,
        AnswerRecord.user_id == case.user_id, AnswerRecord.deleted_at.is_(None)))


def _checked_replacement(db, case, answer_id):
    original = original_answer(db, case)
    replacement = db.get(AnswerRecord, answer_id)
    if (original is None or replacement is None or replacement.id == original.id
            or replacement.user_id != case.user_id or replacement.deleted_at is not None
            or replacement.created_at <= case.created_at
            or (replacement.question, replacement.course_id, replacement.term) !=
               (original.question, original.course_id, original.term)):
        return None
    links = replacement.evidence
    primary = sum(link.citation_use != "supplement" for link in links)
    if not (1 <= primary <= 4 and len(links) <= 6 and len(links) - primary <= 2
            and replacement.sufficiency in {"limited", "supported", "conflict"}):
        return None
    valid = set(db.scalars(select(SourceRecord.id).where(
        SourceRecord.id.in_([link.source_id for link in links]), *ai_evidence_filters(),
        SourceRecord.updated_at <= replacement.created_at)))
    for link in links:
        saved = link.citation_snapshot or {}
        if (link.source_id not in valid or not link.claim or link.claim not in link.source.content_excerpt
                or saved.get("source_version") != _source_version(link.source)
                or not historical_quote_current(db, link)):
            return None
    if [(row.source_id, row.claim) for row in links] == [(row.source_id, row.claim) for row in original.evidence]:
        return None
    return original, replacement


def record_replacement(db, case, actor, answer_id):
    if actor.id != case.user_id:
        raise HTTPException(404, "反馈记录不存在或不可访问。")
    records = _checked_replacement(db, case, answer_id)
    if records is None:
        raise HTTPException(409, "请选择此反馈提交后重新提问并保存、且引用仍有效的更正回答。")
    proof = db.scalar(feedback_events(case.id).where(OperationLog.action == CORRECTION,
        OperationLog.details["replacement_id"].as_integer() == answer_id))
    if proof is None:
        proof = OperationLog(actor_id=actor.id, action=CORRECTION, target_type="feedback", target_id=str(case.id),
                             details={"original_id": records[0].id, "replacement_id": answer_id})
        db.add(proof)
        db.flush()
    return proof


def _invalidated_citation_proofs(db, case, log_id):
    original = original_answer(db, case)
    if original is None:
        return []
    context = db.get(FeedbackCitationContext, case.id)
    links = [link for link in original.evidence if case.target_type == "answer"
             or context and context.evidence_link_id == link.id and link.source_id == case.target_id]
    result = []
    for link in links:
        if db.scalar(select(SourceRecord.id).where(SourceRecord.id == link.source_id, *ai_evidence_filters())):
            continue
        target = SimpleNamespace(target_type="source", target_id=link.source_id, created_at=case.created_at)
        result.extend(resolution_records(db, target, "withdrawn", log_id))
    return result


def proofs(db, case, status, log_id=None):
    result = resolution_records(db, case, status, log_id)
    if status in {"updated", "withdrawn"}:
        result += _invalidated_citation_proofs(db, case, log_id)
    if status == "updated":
        candidates = feedback_events(case.id).where(OperationLog.action == CORRECTION,
                                                     OperationLog.actor_id == case.user_id)
        if log_id is not None:
            candidates = candidates.where(OperationLog.id == log_id)
        for row in db.scalars(candidates.order_by(OperationLog.id.desc()).limit(30)):
            pair = _checked_replacement(db, case, row.details["replacement_id"])
            if pair and pair[0].id == row.details["original_id"]:
                result.append(row)
    return sorted({row.id: row for row in result}.values(), key=lambda row: row.id, reverse=True)[:30]


def dispute_basis(db, case, dispute, previous):
    decision = previous.id if previous else None
    if dispute.proof_id is not None and dispute.source_id is None and dispute.category in {"provenance", "applicability"}:
        if proofs(db, case, "withdrawn", dispute.proof_id):
            return {"dispute": {"category": dispute.category, "next_action": dispute.next_action,
                                "proof_id": dispute.proof_id, "previous_decision_id": decision,
                                "basis": "unavailable"}}
    if dispute.source_id is None or dispute.proof_id is not None:
        raise HTTPException(422, "请选择一项当前来源或一项已核验的失效记录。")
    original = original_answer(db, case)
    source = db.scalar(select(SourceRecord).where(
        SourceRecord.id == dispute.source_id, *ai_evidence_filters()))
    experience_source = select(SourceRecord.id).where(SourceRecord.experience_id == case.target_id)
    applicable = (source is not None and (
        case.target_type == "source" and source.id == case.target_id
        or case.target_type == "experience" and source.id == db.scalar(experience_source)
        or case.target_type == "answer" and original and any(link.source_id == source.id for link in original.evidence)))
    if not applicable:
        raise HTTPException(409, "争议依据须为当前获准使用且与反馈直接关联的来源。")
    return {"dispute": {"category": dispute.category, "next_action": dispute.next_action,
                        "source_id": source.id, "source_version": _source_version(source),
                        "previous_decision_id": decision}}


def _new_evidence(db, case, source_id, decision):
    source = db.scalar(select(SourceRecord).where(
        SourceRecord.id == source_id, SourceRecord.created_at > decision.created_at, *ai_evidence_filters()))
    if source is None or source.course is None or source.school != source.course.school:
        return None
    if source.url and current_permission_evidence(db, source) is None:
        return None
    if case.target_type == "answer":
        original = original_answer(db, case)
        if original is None:
            return None
        course_id, term = original.course_id, original.term
    else:
        target = db.get(SourceRecord, case.target_id) if case.target_type == "source" else db.scalar(
            select(SourceRecord).where(SourceRecord.experience_id == case.target_id))
        if not target or source.id == target.id or source.school != target.school:
            return None
        course_id, term = target.course_id, target.term
    if course_id == source.course_id and term and canonical_term(term) == canonical_term(source.term):
        return source if canonical_term(term) else None
    return None


def reopen(db, case, actor, body):
    references = (body.appeal_id, body.proof_id, body.evidence_source_id)
    if privacy_warnings(body.reason) or sum(value is not None for value in references) != 1:
        raise HTTPException(422, "请填写不含私人联系方式的理由，并选择一项有效依据。")
    prior = latest_event(db, case, FEEDBACK_HANDLE_ACTION)
    latest = latest_event(db, case, FEEDBACK_HANDLE_ACTION, FEEDBACK_REOPEN_ACTION)
    details = {"decision_id": body.decision_id, "proof_id": body.proof_id,
               "appeal_id": body.appeal_id, "evidence_source_id": body.evidence_source_id, "note": body.reason}
    if latest and latest.action == FEEDBACK_REOPEN_ACTION and latest.actor_id == actor.id and all(
            (_feedback_texts(db, [latest])[latest.id] if key == "note" else latest.details.get(key)) == value
            for key, value in details.items()):
        return False
    if (case.status in OPEN or prior is None or prior.id != body.decision_id
            or prior.details["status"] != case.status):
        raise HTTPException(409, "反馈状态已变更，请刷新。")
    if case.target_type == "answer" and original_answer(db, case) is None:
        raise HTTPException(409, "原回答已不可用。")
    if body.appeal_id is not None:
        appeal = db.get(WorkflowAppeal, body.appeal_id)
        valid = (appeal and appeal.owner_id == case.user_id and appeal.workflow == "feedback"
                 and appeal.target_id == case.id and appeal.decision_id == prior.id
                 and appeal.outcome == "revalidation_needed" and appeal.resolved_at is not None)
    elif body.evidence_source_id is not None:
        source = _new_evidence(db, case, body.evidence_source_id, prior)
        valid = source is not None
        if source is not None:
            details["evidence_version"] = _source_version(source)
    else:
        valid = any(row.id > prior.id for status in ("updated", "withdrawn")
                    for row in proofs(db, case, status, body.proof_id))
    if not valid:
        raise HTTPException(409, "需要结案后产生的可核验新依据或对当前决定的复核结论。")
    db.execute(update(Feedback).where(Feedback.id == case.id).values(
        status="pending", handling_note="", handled_by=None, handled_at=None, resolution_log_id=None))
    note = details.pop("note")
    operation = OperationLog(actor_id=actor.id, action=FEEDBACK_REOPEN_ACTION, target_type="feedback",
                             target_id=str(case.id), details=details | {"status": "pending", "previous_status": prior.details["status"]})
    db.add(operation)
    record_private_feedback_text(db, operation, note)
    return True


def owner_replacement(db, answer):
    cases = db.scalars(select(Feedback).outerjoin(FeedbackCitationContext).where(
        Feedback.user_id == answer.user_id, Feedback.status == "updated", Feedback.resolution_log_id.is_not(None),
        ((Feedback.target_type == "answer") & (Feedback.target_id == answer.id))
        | (FeedbackCitationContext.answer_id == answer.id),
    ).order_by(Feedback.handled_at.desc()))
    for case in cases:
        proof = db.get(OperationLog, case.resolution_log_id)
        if proof and proof.action == CORRECTION and proof.details.get("original_id") == answer.id:
            eligible = proofs(db, case, "updated", proof.id)
            if eligible:
                return proof.details["replacement_id"]
    return None
