"""Staff-triggered, advisory revalidation of structured synthetic citation feedback."""

import asyncio
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, Response
from sqlalchemy import or_, select, func
from sqlalchemy.orm import Session

from ..config import settings
from ..course_management import lock_catalog, reviewer_role
from ..database import SessionLocal, get_db
from ..models import AIPublication, Course, EvidenceLink, Experience, Feedback, FeedbackCitationContext, FeedbackVerificationReport
from ..models import OperationLog, SourceRecord, User, utcnow
from ..security import has_role, user_can_sign_in
from . import feedback_governance, llm, workflow_queue
from .ai_review import MIXED_POLICY, _digest, _evidence_version
from .ai_review_claims import canonical_term, classify, scope_term_hints
from .ai_review_mixed import privacy_risk, segments
from .ai_review_retrieval import RESULTS_PER_GROUP, rerank, shortlist
from .ai_review_verification import assess, build_input, llm_verifier, validate_output
from .claim_review import independent_groups
from .feedback import FEEDBACK_REOPEN_ACTION, current_feedback_citation, feedback_cycle, feedback_events, self_review
from .ollama_embeddings import OllamaEmbeddings
from .source_policy import ai_evidence_filters

router = APIRouter(prefix="/api/feedback")
POLICY = "feedback-advisory-v1"
MAX_SOURCES = 32
MAX_CLAIMS = 4
RUN_SECONDS = 55
REVIEWABLE = {"pending", "needs_more_evidence"}

RECOMMENDATIONS = {
    "scope_unresolved": "请明确该反馈所对应的课程、教学班及适用学期。",
    "citation_scope_mismatch": "请提供适用于提问课程及学期的有效来源。",
    "incorrect_quote": "请提交可核对的准确原文及其出处。",
    "version_unknown": "请提供可核对的原引用版本或当时的官方课程记录。",
    "citation_only": "请指出原引用中需要复核的确切原文及出处。",
    "evidence_unavailable": "请提供仍获授权且与该引用相关的出处。",
    "insufficient": "请补充所指学期的官方课程大纲或其他可核实的独立依据。",
    "irrelevant_evidence": "请提供直接涉及该主张的同课程同学期依据。",
    "historical_difference": "请提供能够证明课程安排发生变化的有效依据。",
    "comparable_contradiction": "请补充所指学期的官方大纲，以复核相互矛盾的资料。",
}


@dataclass(frozen=True)
class ReviewContext:
    fingerprint: str
    target: dict
    hold: str | None
    quote: str
    sources: dict[int, SourceRecord]
    versions: dict[int, str]
    target_source: SourceRecord | None = None


def eligible_case(case: Feedback) -> bool:
    return (settings.ai_feedback_review and settings.seed_demo_data and settings.app_env.lower() in {"test", "development"}
            and case.demo_review and case.target_type == "source")


def enabled(case: Feedback, user: User) -> bool:
    return (eligible_case(case) and has_role(user, "reviewer", "admin")
            and user_can_sign_in(user) and case.user_id != user.id)


def _case(db: Session, feedback_id: int, actor: User) -> Feedback:
    case = db.get(Feedback, feedback_id)
    if (case is None or not enabled(case, actor) or self_review(db, case, actor.id)
            or db.get(FeedbackCitationContext, case.id) is None):
        raise HTTPException(404, "反馈复核试点记录不存在或不可访问。")
    return case


def _eligible_sources():
    return select(SourceRecord).where(*ai_evidence_filters(), SourceRecord.demo_data.is_(True),
        or_(SourceRecord.experience_id.is_(None), SourceRecord.experience.has(
            Experience.demo_data.is_(True)
        )))


def _context(db: Session, case: Feedback) -> ReviewContext:
    context = db.get(FeedbackCitationContext, case.id)
    snapshot = context.snapshot if context else {}
    latest_reply = feedback_cycle(db, case.id) or None
    target = {"source_id": case.target_id, "citation_no": snapshot.get("citation_no"),
              "source_version": snapshot.get("source_version"), "course_id": snapshot.get("source_course_id"),
              "requested_course_id": snapshot.get("requested_course_id"), "requested_term": snapshot.get("requested_term"),
              "source_term": snapshot.get("source_term")}
    base = (POLICY, case.status, case.handled_at, latest_reply, case.demo_review,
            context.answer_id if context else None, context.evidence_link_id if context else None, snapshot, target)
    reopening = db.scalar(feedback_events(case.id).where(OperationLog.action == FEEDBACK_REOPEN_ACTION)
                          .with_only_columns(func.max(OperationLog.id)))
    if reopening is not None:
        base += (reopening,)

    def hold(reason: str, *revisions) -> ReviewContext:
        return ReviewContext(_digest(*base, reason, revisions), target, reason, "", {}, {})

    if not context or context.answer_id is None or not context.evidence_link_id:
        return hold("evidence_unavailable")
    source = db.scalar(_eligible_sources().where(SourceRecord.id == case.target_id))
    if not current_feedback_citation(db, case, context, source):
        return hold("evidence_unavailable")
    if not target["source_version"]:
        return hold("version_unknown")
    version = _evidence_version(db, source, MIXED_POLICY)
    if version is None:
        return hold("evidence_unavailable")
    course = db.get(Course, target["course_id"]) if target["course_id"] else None
    if not course or not course.active or source.course_id != course.id or course.school != source.school:
        return hold("scope_unresolved", version)
    if target["requested_course_id"] not in (None, course.id):
        return hold("citation_scope_mismatch", version, course.version)
    link = db.get(EvidenceLink, context.evidence_link_id)
    span = snapshot.get("source_excerpt_span")
    if span is None:
        return hold("citation_only", version, course.version)
    start, end = span["start"], span["end"]
    quote = source.content_excerpt[start:end]
    if not (0 <= start < end <= len(source.content_excerpt)) or not quote or quote != link.claim:
        return hold("incorrect_quote", version, course.version)
    if privacy_risk(quote):
        return hold("evidence_unavailable")
    requested = canonical_term(target["requested_term"] or "")
    applicable = canonical_term(target["source_term"] or "")
    target = target | {"span": [start, end], "citation_use": link.citation_use,
                       "different_requested_term": bool(requested and applicable and requested != applicable)}
    rows = list(db.scalars(_eligible_sources().where(SourceRecord.id != source.id,
        SourceRecord.course_id == course.id, SourceRecord.school == course.school,
        ~select(AIPublication.id).where(AIPublication.experience_id == SourceRecord.experience_id).exists(),
        ).order_by(SourceRecord.id).limit(MAX_SOURCES + 1)))
    versions = {row.id: value for row in rows if (value := _evidence_version(db, row, MIXED_POLICY))}
    fingerprint = _digest(*base, target, version, course.version, [(row.id, versions.get(row.id)) for row in rows])
    # Include a visible hold when the bounded review cannot consider the entire scoped pool.
    if len(rows) > MAX_SOURCES:
        return ReviewContext(fingerprint, target, "insufficient", "", {}, {})
    return ReviewContext(fingerprint, target, None, quote, {row.id: row for row in rows if row.id in versions}, versions, source)


def _claims(quote: str, term: str | None) -> list[dict]:
    result = []
    for segment in segments(quote):
        category, kind = classify(segment["text"])
        hint, ambiguous, offering = scope_term_hints(quote[slice(*segment["context_span"])])
        resolved = term and not ambiguous and not offering and (not hint or hint == [term])
        scope = {"type": "term_specific" if resolved else "unresolved", "term": term if resolved else None,
                 "offering": "restriction_unverified" if offering else "course"}
        result.append({"id": segment["id"], "span": segment["span"], "context_span": segment["context_span"],
                       "kind": kind, "category": category, "scope": scope})
    return result


def _authorize(report_id: int) -> str:
    with SessionLocal() as db:
        report = db.get(FeedbackVerificationReport, report_id)
        if not report or report.state != "running" or report.created_at + timedelta(seconds=RUN_SECONDS) <= utcnow():
            return "evidence_changed"
        case = db.get(Feedback, report.feedback_id)
        actor = db.get(User, report.requested_by)
        return ("ready" if case and actor and _allowed(db, case, actor, report.fingerprint)
                and case.status in REVIEWABLE and _context(db, case).fingerprint == report.fingerprint
                else "evidence_changed")


async def _rank(groups, quote, claims, authorize):
    async def select_groups(embedder=None):
        for claim in claims:
            selected = []
            for bucket, passages in groups.get(claim["id"], {}).items():
                if embedder and authorize() == "ready":
                    passages, _ = await rerank(quote[slice(*claim["span"])], passages, embedder)
                selected.extend(passages[:RESULTS_PER_GROUP])
            claim["evidence"] = [value.reference() for value in selected]
            yield selected

    if settings.embedding_provider == "ollama" and urlsplit(settings.embedding_endpoint).hostname in llm.LOCAL_HOSTS:
        timeout = min(settings.embedding_timeout_seconds, 3)
        try:
            async with asyncio.timeout(timeout), httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
                embedder = OllamaEmbeddings(client, settings.embedding_endpoint, settings.embedding_model,
                                            settings.embedding_dimensions).for_job()
                candidates = [selected async for selected in select_groups(embedder)]
                return candidates, {"model": settings.embedding_model, "digest": embedder.model_digest} if embedder.model_digest else None
        except (ValueError, TimeoutError, httpx.HTTPError):
            pass
    return [selected async for selected in select_groups()], None


def _finding(claim: dict, evidence: list[dict]) -> str:
    if claim["kind"] in {"subjective", "advice"}:
        return {"subjective": "subjective_experience", "advice": "learning_advice"}[claim["kind"]]
    verification = claim.get("verification", {})
    verdict = verification.get("verdict")
    if claim["scope"]["type"] != "term_specific" or verdict == "possible_conflict":
        return "scope_unresolved"
    if verdict in {"conflict", "contradicted"}:
        return "comparable_contradiction"
    if verification.get("historical_difference"):
        return "historical_difference"
    if evidence and all(row["stance"] == "irrelevant" for row in evidence):
        return "irrelevant_evidence"
    if verdict in {"single_source_support", "source_support", "independent_support"}:
        return verdict
    return "insufficient"


def _result(category, target, **details) -> dict:
    return {"finding": category, "target": target, "recommendation": RECOMMENDATIONS.get(category), **details}


async def _verify(report_id: int, context: ReviewContext) -> dict:
    if context.hold:
        return _result(context.hold, context.target)
    quote = context.quote
    claims = _claims(quote, canonical_term(context.target["source_term"] or ""))
    if not claims or len(claims) > MAX_CLAIMS:
        return _result("citation_only", context.target)
    factual = [claim for claim in claims if claim["kind"] == "fact"]
    comparable = [claim for claim in claims if claim["kind"] in {"fact", "subjective"}]
    groups = shortlist(quote, comparable, context.sources.values(), lambda row: context.versions.get(row.id),
                       include_later_history=True)
    authorize = lambda: _authorize(report_id)
    candidates, embedding = await _rank(groups, quote, comparable, authorize)
    for claim in factual:
        claim["retrieval_status"] = "compared" if claim["scope"]["type"] == "term_specific" else "not_compared"
    bundle = build_input(comparable, quote, tuple(item for group in candidates for item in group), context.sources)
    provider = None
    judgments = {}
    sources = context.sources
    target_id = context.target["source_id"]
    origins = independent_groups([context.target_source, *sources.values()])
    shared_with_target = {source_id for source_id in sources if origins[source_id] == origins[target_id]}
    if bundle.passages:
        if authorize() != "ready":
            raise llm.Unavailable("evidence_changed", retry=False, fallback=False)
        dispatch = llm.review_dispatch.set(llm.ReviewDispatch(None, "feedback_review", authorize, feedback_report_id=report_id))
        try:
            reply = await llm_verifier(bundle.request)
            judgments = validate_output(reply.value, bundle)
            provider = reply.provenance
        finally:
            llm.review_dispatch.reset(dispatch)
        independent_rows = {claim_id: [row for row in rows if row["source_id"] not in shared_with_target]
                            for claim_id, rows in judgments.items()}
        assess(factual, independent_rows, list(bundle.omitted), sources)
    comparisons = []
    for claim in claims:
        evidence = judgments.get(claim["id"], [])
        verdict = _finding(claim, evidence)
        source_ids = {row["source_id"] for row in evidence if row["stance"] != "irrelevant"}
        shared = bool(source_ids & shared_with_target) or len({origins[source_id] for source_id in source_ids}) < len(source_ids)
        comparisons.append({"kind": claim["kind"], "category": claim["category"], "finding": verdict,
                            "scope": claim["scope"], "span": [context.target["span"][0] + offset for offset in claim["span"]],
                            "shared_origin_warning": shared,
                            "sufficiency": claim.get("verification", {}).get("verdict", "not_compared"),
                            "evidence": [row | {"source_version": context.versions[row["source_id"]],
                                                "term": context.sources[row["source_id"]].term} for row in evidence]})
    priority = ("comparable_contradiction", "scope_unresolved", "historical_difference", "irrelevant_evidence",
                "insufficient", "independent_support", "source_support", "single_source_support",
                "learning_advice", "subjective_experience")
    category = next(item for item in priority if any(row["finding"] == item for row in comparisons))
    return _result(category, context.target, comparisons=comparisons, provider=provider, embedding=embedding)


def _view(report: FeedbackVerificationReport, context: ReviewContext) -> dict:
    result = {"id": report.id, "policy": report.policy}
    if report.fingerprint != context.fingerprint or report.state == "stale":
        return result | {"state": "stale"}
    if report.state == "running" and report.created_at + timedelta(seconds=RUN_SECONDS) <= utcnow():
        return result | {"state": "unavailable", "reason": "verification_timeout"}
    if report.state != "completed":
        return result | {"state": report.state, **report.result}
    details = report.result | {"comparisons": [
        claim | {"evidence": [row | {"quote": context.sources[row["source_id"]].content_excerpt[slice(*row["span"])]
                                    if row["span"] is not None else None} for row in claim["evidence"]]}
        for claim in report.result.get("comparisons", [])
    ]}
    return result | {"state": "completed", "valid": True, **details}


FeedbackID = Annotated[int, Path(ge=1, le=2**63 - 1)]


@router.get("/{feedback_id}/verification")
def status(feedback_id: FeedbackID, response: Response, db: Session = Depends(get_db),
           actor: User = Depends(reviewer_role)):
    case = _case(db, feedback_id, actor)
    report = db.scalar(select(FeedbackVerificationReport).where(
        FeedbackVerificationReport.feedback_id == case.id).order_by(FeedbackVerificationReport.id.desc()).limit(1))
    response.headers["Cache-Control"] = "private, no-store"
    return {"report": _response(db, report, _context(db, case)) if report else None}


def _response(db, report, context):
    return _view(report, context) | {"governance": feedback_governance.receipts(db, report.id)}


def _complete(db, case, report, context):
    feedback_governance.apply(db, case, report, context, RECOMMENDATIONS)
    db.commit()
    # A reconciliation can make an old citation unavailable within this transaction.
    # Evaluate display against the committed source state before returning quotations.
    if any(row["action"] == "suspend" for row in feedback_governance.receipts(db, report.id)):
        db.expire_all()
        context = _context(db, db.get(Feedback, case.id))
    return _response(db, report, context)


def _audit(db, actor, report, action):
    managed = workflow_queue.active.get() is not None
    db.add(OperationLog(actor_id=None if managed else actor.id, action=action, target_type="feedback",
                        target_id=str(report.feedback_id), result="success",
                        details={"report_id": report.id, "policy": report.policy, "state": report.state,
                                 **({"initiated_by": actor.id, "actor_type": "system"} if managed else {})}))


def _allowed(db, case, actor, revision):
    if workflow_queue.active.get() is not None:
        return eligible_case(case) and workflow_queue.still_claimed(db, revision)
    return enabled(case, actor) and not self_review(db, case, actor.id)


@router.post("/{feedback_id}/verification")
async def run(feedback_id: FeedbackID, response: Response, db: Session = Depends(get_db),
              actor: User = Depends(reviewer_role)):
    lock_catalog(db)
    case = _case(db, feedback_id, actor)
    response.headers["Cache-Control"] = "private, no-store"
    return await _run(db, case, actor, _context(db, case))


async def run_task(db, case, actor, lease):
    lock_catalog(db)
    if case is not None:
        db.refresh(case)
    if not case or not eligible_case(case):
        return {"state": "stale"}
    if case.status != "pending":
        committed = feedback_governance.waiting_report(db, case)
        if committed and committed.fingerprint == lease.revision:
            return {"state": "completed", "id": committed.id}
        return {"state": "stale"}
    context = _context(db, case)
    if lease.revision != context.fingerprint or not _allowed(db, case, actor, context.fingerprint):
        return {"state": "stale"}
    return await _run(db, case, actor, context)


async def _run(db, case, actor, context):
    if case.status not in REVIEWABLE:
        raise HTTPException(409, "已结案反馈不能重新发起试点复核。")
    waiting = feedback_governance.waiting_report(db, case)
    if waiting is not None:
        return _response(db, waiting, context)
    prior = db.scalar(select(FeedbackVerificationReport).where(
        FeedbackVerificationReport.feedback_id == case.id, FeedbackVerificationReport.fingerprint == context.fingerprint,
    ))
    if prior and prior.state == "completed":
        return _complete(db, case, prior, context)
    if prior is not None:
        if workflow_queue.active.get() is None:
            return _response(db, prior, context)
        if prior.state == "running" and prior.created_at + timedelta(seconds=RUN_SECONDS) > utcnow():
            return {"state": "unavailable", "task_reason": "report_running"}
        if prior.state not in {"running", "unavailable"}:
            return _response(db, prior, context)
        if prior.state == "unavailable" and prior.result.get("reason") not in workflow_queue.TRANSIENT:
            return _response(db, prior, context)
        report = prior
        report.requested_by, report.created_at = actor.id, utcnow()
        report.state, report.result = "running", {}
    else:
        report = FeedbackVerificationReport(feedback_id=case.id, fingerprint=context.fingerprint, requested_by=actor.id,
                                            policy=POLICY, state="running", result={})
        db.add(report)
    db.flush()
    _audit(db, actor, report, "feedback_verification.request")
    report_id = report.id
    db.commit()
    try:
        async with asyncio.timeout(RUN_SECONDS - 2):
            result = await _verify(report_id, context)
        state = "completed"
    except llm.Unavailable as error:
        state, result = "unavailable", {"reason": error.reason, "retry_after": error.delay}
    except TimeoutError:
        state, result = "unavailable", {"reason": "verification_timeout"}
    except (ValueError, TypeError):
        state, result = "unavailable", {"reason": "verification_invalid_output"}

    # Refresh the identity map after asynchronous provider work. Final writes share the existing catalog lock.
    db.expire_all()
    lock_catalog(db)
    case = db.get(Feedback, report.feedback_id)
    final = _context(db, case)
    if workflow_queue.active.get() is not None and not workflow_queue.still_claimed(db):
        return {"state": "stale", "id": report_id}
    if not _allowed(db, case, actor, report.fingerprint) or final.fingerprint != report.fingerprint:
        state, result = "stale", {}
    report.state, report.result = state, result
    _audit(db, actor, report, "feedback_verification.result")
    return _complete(db, case, report, final)
