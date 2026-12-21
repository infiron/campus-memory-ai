"""Execute the approved synthetic feedback actions under the catalog lock."""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (
    AIPublication, AIPublicationClaim, AIPublicationClaimEvidence, AIPublicationEvidence,
    AnswerRecord, EvidenceLink, Experience, Feedback, FeedbackCitationContext,
    FeedbackGovernanceExecution, FeedbackVerificationReport, OperationLog, SourceRecord,
)
from . import workflow_queue
from .ai_review import _digest
from .ai_review_decision import suspend_invalid_publications
from .automatic_publication import invalid_automatic_publication
from .feedback import feedback_cycle, record_handling

POLICY = "feedback-governance-v1"
REQUEST_FINDINGS = {"comparable_contradiction", "historical_difference", "insufficient"}
MAX_SUSPENSIONS = 16


def enabled(case: Feedback) -> bool:
    return (settings.ai_feedback_auto_governance and settings.seed_demo_data
            and settings.app_env.lower() in {"development", "test"} and case.demo_review)


def receipts(db: Session, report_id: int) -> list[dict]:
    return [{"id": row.id, "action": row.action, "target_type": row.target_type, "target_id": row.target_id,
             "policy": row.policy, "result": row.result}
            for row in db.scalars(select(FeedbackGovernanceExecution).where(
                FeedbackGovernanceExecution.report_id == report_id,
            ).order_by(FeedbackGovernanceExecution.id))]


def waiting_report(db: Session, case: Feedback) -> FeedbackVerificationReport | None:
    if case.status != "needs_more_evidence":
        return None
    return db.scalar(select(FeedbackVerificationReport).join(FeedbackGovernanceExecution).where(
        FeedbackGovernanceExecution.feedback_id == case.id,
        FeedbackGovernanceExecution.cycle == feedback_cycle(db, case.id),
        FeedbackGovernanceExecution.action == "request_evidence",
    ))


def _bound_source(db: Session, case: Feedback, target: dict) -> SourceRecord | None:
    context = db.get(FeedbackCitationContext, case.id)
    if (not context or not target.get("source_version")
            or context.snapshot.get("source_version") != target["source_version"]
            or context.snapshot.get("source_course_id") != target.get("course_id")
            or target.get("source_id") != case.target_id):
        return None
    return db.scalar(select(SourceRecord)
        .join(EvidenceLink, EvidenceLink.source_id == SourceRecord.id)
        .join(AnswerRecord, AnswerRecord.id == EvidenceLink.answer_id)
        .where(SourceRecord.id == case.target_id, SourceRecord.demo_data.is_(True),
               SourceRecord.course_id == target["course_id"], EvidenceLink.id == context.evidence_link_id,
               AnswerRecord.id == context.answer_id, AnswerRecord.user_id == case.user_id,
               AnswerRecord.deleted_at.is_(None)))


def _receipt(db, report, cycle, action, key, target_type, target_id, version, evidence, publication_id=None):
    row = FeedbackGovernanceExecution(feedback_id=report.feedback_id, report_id=report.id,
        publication_id=publication_id, cycle=cycle, action=action, execution_key=key, policy=POLICY,
        target_type=target_type, target_id=target_id, target_version=version, evidence=evidence, result="executed")
    db.add(row)
    db.flush()
    db.add(OperationLog(actor_id=None, action=f"feedback_governance.{action}", target_type="feedback",
        target_id=str(report.feedback_id), result="success", details={"actor_type": "system", "policy": POLICY,
        "receipt_id": row.id, "report_id": report.id, "affected_type": target_type, "affected_id": target_id}))


def _suspend(db: Session, source: SourceRecord, report: FeedbackVerificationReport, cycle: int) -> None:
    legacy = AIPublicationEvidence
    claim_proof = AIPublicationClaimEvidence
    claims = AIPublicationClaim
    dependencies = select(legacy.publication_id).where(legacy.source_id == source.id)
    claim_dependencies = select(claims.publication_id).join(claim_proof).where(claim_proof.source_id == source.id)
    due = list(db.scalars(select(AIPublication).join(Experience, Experience.id == AIPublication.experience_id).where(
        AIPublication.closed_at.is_(None), AIPublication.suspended_at.is_(None),
        AIPublication.course_id == source.course_id, Experience.status == "published", Experience.demo_data.is_(True),
        or_(AIPublication.experience_id == source.experience_id, AIPublication.id.in_(dependencies),
            AIPublication.id.in_(claim_dependencies)), invalid_automatic_publication(),
    ).order_by(AIPublication.id).limit(MAX_SUSPENSIONS)))
    if not due:
        return
    suspend_invalid_publications(db, publication_ids=[row.id for row in due])
    for publication in due:
        if publication.suspended_at is None:
            continue
        references = [{"source_id": row.source_id, "updated_at": row.source_updated_at.isoformat(),
                       "proof_id": row.proof_id}
                      for row in db.scalars(select(legacy).where(legacy.publication_id == publication.id)
                                           .order_by(legacy.source_id))]
        references.extend({"source_id": row.source_id, "updated_at": row.source_updated_at.isoformat(),
                           "source_version": row.source_fingerprint, "proof_id": row.proof_id,
                           "claim_id": claim_id}
                          for row, claim_id in db.execute(select(claim_proof, claims.claim_id).join(claims).where(
                              claims.publication_id == publication.id).order_by(claims.claim_id, claim_proof.source_id)))
        version = _digest(publication.id, publication.report_id, publication.course_id, publication.course_version)
        key = _digest(POLICY, "suspend", publication.id)
        _receipt(db, report, cycle, "suspend", key, "experience", publication.experience_id,
                 version, references, publication_id=publication.id)


def _gap(result: dict) -> str:
    target = result.get("target") or {}
    claims = [(row.get("kind"), row.get("category"), row.get("span"), row.get("finding"))
              for row in result.get("comparisons", []) if row.get("kind") == "fact"]
    return _digest(result.get("finding"), target.get("source_id"), target.get("source_term"), claims)


def apply(db: Session, case: Feedback, report: FeedbackVerificationReport, context, recommendations) -> None:
    """Check the finalized report before writing. The caller owns the transaction."""
    if (not enabled(case) or case.status != "pending" or report.state != "completed"
            or report.feedback_id != case.id or context.fingerprint != report.fingerprint
            or report.result.get("target") != context.target):
        return
    source = _bound_source(db, case, context.target)
    if source is None:
        return
    cycle = feedback_cycle(db, case.id)
    _suspend(db, source, report, cycle)

    finding = report.result.get("finding")
    note = recommendations.get(finding)
    if (context.hold or finding not in REQUEST_FINDINGS or not note
            or note != report.result.get("recommendation") or not report.result.get("provider")):
        return
    evidence = []
    for claim in report.result.get("comparisons", []):
        if claim["kind"] != "fact":
            continue
        for row in claim["evidence"]:
            source_id = row["source_id"]
            if row.get("span") and context.versions.get(source_id) == row.get("source_version"):
                evidence.append({key: row[key] for key in ("source_id", "source_version", "span", "bucket")})
    if not evidence:
        return
    if workflow_queue.enabled():
        prior = list(db.scalars(select(FeedbackVerificationReport.result).join(FeedbackGovernanceExecution).where(
            FeedbackGovernanceExecution.feedback_id == case.id,
            FeedbackGovernanceExecution.action == "request_evidence",
        )))
        if len(prior) >= workflow_queue.MAX_REQUESTS or any(_gap(saved) == _gap(report.result) for saved in prior):
            report.result = report.result | {"task_reason": "supplement_limit" if len(prior) >= workflow_queue.MAX_REQUESTS
                                             else "supplement_unchanged"}
            return
    key = _digest(POLICY, "request_evidence", case.id, cycle)
    if db.scalar(select(FeedbackGovernanceExecution.id).where(FeedbackGovernanceExecution.execution_key == key)):
        return
    if not record_handling(db, case, status="needs_more_evidence", note=note, actor_id=None,
                           details={"actor_type": "system", "policy": POLICY, "report_id": report.id}):
        return
    _receipt(db, report, cycle, "request_evidence", key, "source", source.id,
             context.target["source_version"], evidence)
