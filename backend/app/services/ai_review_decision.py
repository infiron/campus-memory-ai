"""Deterministic recommendations and bounded actions for synthetic AI review."""

from dataclasses import dataclass
from hashlib import sha256

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..course_management import lock_catalog
from ..models import AIAutomatedEvidenceRequest, AIPublication, AIPublicationEvidence, AIReviewJob, AIReviewReport, Experience, ExperienceAttachment
from ..models import AIPublicationClaim, AIPublicationClaimEvidence, AIPublicationManifest
from ..models import OperationLog, ReviewLog, SourceRecord, utcnow
from .ai import FIELDS
from .ai_review_claims import canonical_term
from .ai_review_mixed import privacy_risk
from .automatic_publication import MINIMUM_INDEPENDENT_ORIGINS, invalid_automatic_publication
from .automatic_publication import open_automatic_publication, requires_governance_restore
from .claim_review import independent_groups, score_eligibility_reason
from .input_policy import privacy_warnings
from .permission_records import current_permission_evidence
from .publication import experience_metadata, make_internal_source

POLICY_VERSION = "synthetic-decision-v1"
MIXED_DECISION_POLICY = "synthetic-mixed-decision-v1"
SUSPENSION_REASON = "支持自动发布的证据已变更，经验已暂停公开并转人工复核。"

EVIDENCE_TERMS = {
    "assessment_method": "考核方式", "grade_weight": "成绩占比", "assignment_requirement": "作业要求",
    "lab_requirement": "实验要求", "teaching_content": "教学内容",
}


@dataclass(frozen=True)
class Witness:
    source: SourceRecord
    origin_id: int
    proof_id: int | None


@dataclass(frozen=True)
class ClaimSupport:
    claim: dict
    witnesses: tuple[Witness, ...]


@dataclass(frozen=True)
class Decision:
    action: str
    reason: str
    request_text: str = ""
    witnesses: tuple[Witness, ...] = ()
    claim_support: tuple[ClaimSupport, ...] = ()
    requested_ids: tuple[int, ...] = ()


def review_cycle(db: Session, experience_id: int) -> int:
    # Replies and automated decisions stay in the same cycle. A human return or reopening starts another.
    return db.scalar(select(func.max(ReviewLog.id)).where(
        ReviewLog.experience_id == experience_id,
        ReviewLog.action.in_(("return", "reopen_revision", "reopen_rejected")),
    )) or 0


def _supporting_witnesses(db: Session, exp: Experience, claim: dict, sources: dict[int, SourceRecord]) -> tuple[Witness, ...]:
    supporting = {
        row["source_id"] for row in claim["verification"]["judgments"]
        if row["bucket"] == "same_term" and row["stance"] == "supports" and not row["offering_restricted"]
    }
    eligible = {}
    for source_id in supporting:
        row = sources[source_id]
        if (row.unresolved_conflict or row.major_course_change or score_eligibility_reason(row)
                or (row.claim_review or {}).get("origin") != "independent"):
            continue
        if row.experience is not None and (row.experience.submitter_id == exp.submitter_id
                                           or db.scalar(open_automatic_publication(row.experience_id))):
            continue
        proof = current_permission_evidence(db, row) if row.url else None
        if row.url and proof is None:
            continue
        eligible[source_id] = proof.id if proof else None
    # Group the whole reviewed set to preserve transitive links between copies or known origins.
    origins = independent_groups(list(sources.values()))
    return tuple(Witness(sources[source_id], origins[source_id], eligible[source_id])
                 for source_id in sorted(eligible))


def decide(db: Session, exp: Experience, payload: dict | None, sources: dict[int, SourceRecord]) -> Decision:
    if (not exp.demo_data or not exp.confirmed or exp.publication_authorized_at is None
            or not exp.course.active or exp.source):
        return Decision("hold", "publication_precondition")
    check_risk = privacy_risk if payload and payload.get("schema_version") == 2 else privacy_warnings
    if any(check_risk(value) for value in [exp.raw_text, exp.term, *(getattr(exp, field) for field in FIELDS)]):
        return Decision("hold", "privacy")
    if not payload or payload.get("verification", {}).get("state") != "completed":
        return Decision("hold", "verification_unavailable")
    if payload.get("schema_version") == 2:
        return _decide_mixed(db, exp, payload, sources)
    claims = payload["claims"]
    if any(claim.get("verification", {}).get("verdict") in {"contradicted", "conflict", "possible_conflict"}
           for claim in claims):
        return Decision("hold", "evidence_conflict")
    if payload["truncated"] or len(claims) != 1 or claims[0]["kind"] != "fact":
        return Decision("hold", "full_fact_required")
    claim = claims[0]
    # The full submission is published, so only surrounding whitespace and sentence punctuation may be omitted.
    punctuation = " \r\n\t。！？!?；;，,."
    quote = exp.raw_text[slice(*claim["span"])]
    if exp.raw_text.strip(punctuation) != quote.strip(punctuation):
        return Decision("hold", "full_fact_required")
    term = canonical_term(exp.term)
    scope = claim["scope"]
    if (not term or scope["type"] != "term_specific" or scope["term"] != term
            or scope["offering"] != "unspecified"):
        return Decision("hold", "scope_unresolved")
    verification = claim["verification"]
    if verification["reason"] == "review_budget":
        return Decision("hold", "review_coverage")
    if verification["verdict"] == "independent_support":
        witnesses = _supporting_witnesses(db, exp, claim, sources)
        if len({item.origin_id for item in witnesses}) >= MINIMUM_INDEPENDENT_ORIGINS:
            return Decision("publish", "independent_threshold", witnesses=witnesses)
    if not claim["evidence"]:
        return Decision("hold", "no_reviewed_context")
    if db.scalar(select(AIAutomatedEvidenceRequest.id).where(
        AIAutomatedEvidenceRequest.experience_id == exp.id,
        AIAutomatedEvidenceRequest.cycle == review_cycle(db, exp.id),
    )):
        return Decision("hold", "automatic_request_used")
    topic = EVIDENCE_TERMS.get(claim["category"], "该课程事实")
    return Decision("request_evidence", "insufficient_independent_evidence",
                    f"请提供可核查且获准使用的{term}学期{topic}依据，并注明来源和适用范围。")



def _possible_origins(witnesses: tuple[Witness, ...], pairs: list[list[int]]) -> int:
    roots = {item.source.id: item.origin_id for item in witnesses}

    def root(origin):
        while roots_by_origin[origin] != origin:
            origin = roots_by_origin[origin]
        return origin

    roots_by_origin = {origin: origin for origin in roots.values()}
    for left, right in pairs:
        if left in roots and right in roots:
            roots_by_origin[root(roots[left])] = root(roots[right])
    return len({root(origin) for origin in roots.values()})


def _decide_mixed(db: Session, exp: Experience, payload: dict, sources: dict[int, SourceRecord]) -> Decision:
    claims = payload["claims"]
    if payload["truncated"] or not payload["coverage"]["complete"] or not claims:
        return Decision("hold", "review_coverage")
    risk = payload["quality"]
    if risk["risk"]:
        return Decision("hold", "content_risk")
    if risk["reposts"]:
        return Decision("hold", "duplicate_risk")

    term = canonical_term(exp.term)
    support = []
    missing = []
    # Scan every claim before asking for supplementation. Any unresolved conflict or risk takes priority.
    for claim in claims:
        if claim["kind"] in {"subjective", "advice"}:
            check = risk["checks"].get(str(claim["id"]))
            if not check or check["risk"] or check["embedded_fact"]:
                return Decision("hold", "content_risk")
            if not check["relevant"] or (claim["kind"] == "advice" and not check["actionable"]):
                return Decision("hold", "nonfactual_revision")
            scope = claim["scope"]
            if scope["reason"] == "term_mismatch":
                return Decision("hold", "scope_unresolved")
            continue
        scope = claim["scope"]
        if (claim["kind"] != "fact" or not term or scope["type"] != "term_specific"
                or scope["term"] != term or scope["offering"] != "unspecified"):
            return Decision("hold", "scope_unresolved")
        verified = claim["verification"]
        if verified["verdict"] in {"contradicted", "conflict", "possible_conflict"}:
            return Decision("hold", "evidence_conflict")
        if verified["reason"] == "review_budget":
            return Decision("hold", "review_coverage")
        witnesses = _supporting_witnesses(db, exp, claim, sources)
        if (verified["verdict"] == "independent_support"
                and len({item.origin_id for item in witnesses}) >= MINIMUM_INDEPENDENT_ORIGINS):
            if _possible_origins(witnesses, risk["shared_origins"]) < MINIMUM_INDEPENDENT_ORIGINS:
                return Decision("hold", "duplicate_risk")
            support.append(ClaimSupport(claim, witnesses))
        else:
            missing.append(claim)
    if not missing:
        return Decision("publish", "mixed_verified", claim_support=tuple(support))
    if not any(claim["evidence"] for claim in claims if claim["kind"] == "fact"):
        return Decision("hold", "no_reviewed_context")
    if db.scalar(select(AIAutomatedEvidenceRequest.id).where(
        AIAutomatedEvidenceRequest.experience_id == exp.id,
        AIAutomatedEvidenceRequest.cycle == review_cycle(db, exp.id),
    )):
        return Decision("hold", "automatic_request_used")
    items = "；".join(
        f"主张 {claim['id']}（{term} {EVIDENCE_TERMS.get(claim['category'], '课程事实')}）"
        for claim in missing
    )
    return Decision("request_evidence", "insufficient_independent_evidence",
                    f"请提供获准使用且可核查的依据，并注明来源和适用范围：{items}。",
                    requested_ids=tuple(claim["id"] for claim in missing))

def _log(db: Session, exp: Experience, action: str, reason: str, *, policy: str = POLICY_VERSION, **detail) -> None:
    db.add(OperationLog(actor_id=None, target_type="experience", target_id=str(exp.id),
                        action=f"ai4.{action}", details={"reason": reason, "policy": policy,
                                                       "revision": exp.ai_review_revision, **detail}))


def apply_decision(db: Session, exp: Experience, report: AIReviewReport, decision: Decision, mode: str) -> None:
    if mode == "synthetic" and decision.action == "publish" and requires_governance_restore(db, exp.id):
        decision = Decision("hold", "administrator_restore_required")
    if decision.action == "publish" and db.scalar(select(ExperienceAttachment.id).where(
            ExperienceAttachment.experience_id == exp.id, ExperienceAttachment.submitted_at.is_not(None)).limit(1)):
        decision = Decision("hold", "private_attachment_manual_review")
    executed = mode == "synthetic" and decision.action != "hold"
    mixed = (report.claim_payload or {}).get("schema_version") == 2
    policy = MIXED_DECISION_POLICY if mixed else POLICY_VERSION
    decision_payload = {"policy": policy, "action": decision.action, "reason": decision.reason,
                        "executed": executed, "mode": mode}
    if decision.requested_ids:
        decision_payload["requested_claim_ids"] = list(decision.requested_ids)
    if report.claim_payload is not None:
        report.claim_payload = {**report.claim_payload, "decision": decision_payload}
    _log(db, exp, decision.action if executed else "recommendation", decision.reason, report_id=report.id,
         recommended_action=decision.action, policy=policy)
    if not executed:
        return
    if decision.action == "request_evidence":
        db.add(AIAutomatedEvidenceRequest(experience_id=exp.id, report_id=report.id,
                                         cycle=review_cycle(db, exp.id), reason=decision.request_text))
        exp.status = "needs_more_evidence"
        exp.review_reason = decision.request_text
        exp.updated_at = utcnow()
        return

    # Automated agreement creates no reviewed source-origin assessment for this new publication.
    claim_group = "ai4:" + sha256(exp.raw_text.encode("utf-8")).hexdigest()
    source = make_internal_source(db, exp, None, claim_group, date_reviewed=False)
    publication = AIPublication(experience_id=exp.id, report_id=report.id, course_id=exp.course_id,
                                course_version=exp.course.version)
    db.add(publication)
    db.flush()
    if mixed:
        db.add(AIPublicationManifest(publication_id=publication.id, factual_claim_count=len(decision.claim_support),
                                    policy_version=policy))
        db.flush()
        fingerprints = {row["source_id"]: row["version"] for row in report.snapshot}
        for item in decision.claim_support:
            row = AIPublicationClaim(publication_id=publication.id, claim_id=item.claim["id"],
                                     span_start=item.claim["span"][0], span_end=item.claim["span"][1],
                                     scope=item.claim["scope"])
            db.add(row)
            db.flush()
            db.add_all(AIPublicationClaimEvidence(
                claim_row_id=row.id, source_id=witness.source.id, origin_id=witness.origin_id,
                source_updated_at=witness.source.updated_at, proof_id=witness.proof_id,
                source_fingerprint=fingerprints[witness.source.id],
            ) for witness in item.witnesses)
    else:
        db.add_all(AIPublicationEvidence(
            publication_id=publication.id, source_id=item.source.id, origin_id=item.origin_id,
            source_updated_at=item.source.updated_at, proof_id=item.proof_id,
        ) for item in decision.witnesses)
    exp.status = "published"
    exp.published_metadata = experience_metadata(exp)
    exp.review_reason = ""
    exp.updated_at = utcnow()
    source.published_at = exp.updated_at


def close_publication(db: Session, experience_id: int) -> None:
    for publication in db.scalars(open_automatic_publication(experience_id)).all():
        publication.closed_at = utcnow()


def latest_decision_report(db: Session, exp: Experience) -> dict:
    result = db.scalar(select(AIReviewReport.claim_payload).join(AIReviewJob, AIReviewReport.job_id == AIReviewJob.id)
                       .where(AIReviewJob.experience_id == exp.id, AIReviewJob.revision == exp.ai_review_revision)
                       .order_by(AIReviewJob.id.desc()).limit(1))
    return result or {}


def reconcile_publications(sessions) -> None:
    due = select(AIPublication.id).where(
        AIPublication.closed_at.is_(None), AIPublication.suspended_at.is_(None), invalid_automatic_publication(),
    ).limit(1)
    with sessions() as db:
        if db.scalar(due) is None:
            return
    with sessions.begin() as db:
        lock_catalog(db)
        suspend_invalid_publications(db)


def suspend_invalid_publications(db: Session, *, publication_ids: list[int] | None = None) -> int:
    db.flush()
    statement = select(AIPublication).where(
        AIPublication.closed_at.is_(None), AIPublication.suspended_at.is_(None), invalid_automatic_publication(),
    )
    if publication_ids is not None:
        statement = statement.where(AIPublication.id.in_(publication_ids))
    publications = db.scalars(statement.order_by(AIPublication.id).limit(100)).all()
    for publication in publications:
        publication.suspended_at = utcnow()
        exp = db.get(Experience, publication.experience_id)
        if exp is None or exp.status != "published":
            continue
        exp.status = "pending_review"
        exp.review_reason = SUSPENSION_REASON
        exp.updated_at = publication.suspended_at
        if exp.source:
            exp.source.status = "withdrawn"
            exp.source.withdrawal_reason = SUSPENSION_REASON
        _log(db, exp, "suspend", "evidence_threshold_lost", report_id=publication.report_id)
    return len(publications)
