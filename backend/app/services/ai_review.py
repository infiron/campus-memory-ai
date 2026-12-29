"""Synthetic shadow review. All writes are limited to review and audit records."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import timedelta
from hashlib import sha256
import json
from random import random
import re
import unicodedata
from uuid import uuid4

from httpx import HTTPStatusError
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, joinedload

from ..config import settings
from ..course_management import lock_catalog
from ..database import SessionLocal
from ..models import AIReviewCheckpoint, AIReviewJob, AIReviewReport, Experience, LLMAttempt, OperationLog, SourceRecord, utcnow
from .ai import FIELDS, UNKNOWN
from . import llm
from .ai_review_claims import EXTRACTOR_VERSION, mock_claim_provider, validate_claims
from .ai_review_retrieval import (
    ClaimEmbedder, ClaimGroups, ClaimPassage, Embedder, RESULTS_PER_GROUP, adapt_embedder, rerank, shortlist,
)
from .ai_review_schema import ReviewOutput
from .ai_review_mixed import (
    DUPLICATE_SHORTLIST, MAX_CLAIMS, MAX_DUPLICATE_CANDIDATES, MAX_TEXT, MIXED_POLICY, MIXED_VERSION,
    Provider as MixedProvider, factual_batches, privacy_risk, segments, validate_extraction, validate_quality,
)
from .ai_review_decision import apply_decision, decide, reconcile_publications
from .ai_review_verification import (
    VERIFICATION_TIMEOUT, VERIFIER_VERSION, VerificationProvider, assess, build_input,
    validate_output,
)
from .claim_review import comparison_text, known_term, source_scope
from .input_policy import privacy_warnings
from .ollama_embeddings import OllamaEmbeddings
from .permission_records import current_permission_evidence
from .retrieval import tokenize
from .source_policy import ai_evidence_filters, public_source_filters

LEGACY_POLICY_VERSION = "shadow-v1"
STRUCTURED_POLICY_VERSION = "shadow-v2"
POLICY_VERSION = STRUCTURED_POLICY_VERSION
VERIFICATION_POLICY_VERSION = "shadow-v3"
CLAIM_POLICIES = (STRUCTURED_POLICY_VERSION, VERIFICATION_POLICY_VERSION, MIXED_POLICY)
SUPPORTED_POLICIES = (LEGACY_POLICY_VERSION, *CLAIM_POLICIES)
MODEL_VERSION = "local-mock-v1"
MAX_ATTEMPTS = 3
LEASE_SECONDS = 30
VERIFICATION_LEASE_SECONDS = 60
PROVIDER_TIMEOUT_SECONDS = 5
SOURCE_LIMIT = 6
SCAN_LIMIT = 100


@dataclass(frozen=True)
class Candidate:
    source_id: int
    version: str
    scope: str
    passage: str


@dataclass(frozen=True)
class ReviewInput:
    text: str
    candidates: tuple[Candidate | ClaimPassage, ...]


@dataclass(frozen=True)
class Lease:
    job_id: int
    token: str
    policy_version: str


Provider = Callable[[ReviewInput], Awaitable[object]]
ClaimProvider = Callable[[str], Awaitable[object]]


def pilot_enabled() -> bool:
    return settings.ai_review_shadow and settings.seed_demo_data and settings.app_env.lower() in {"development", "test"}


def _digest(*values: object) -> str:
    payload = json.dumps(values, ensure_ascii=False, separators=(",", ":"), default=str)
    return sha256(payload.encode("utf-8")).hexdigest()


def _submission_version(exp: Experience) -> str:
    return _digest(exp.course_id, exp.course.school, exp.course.version, exp.term, exp.raw_text, exp.experience_date,
                   exp.author_visibility, exp.publication_authorized_at, exp.submitted_at,
                   *(getattr(exp, field) for field in FIELDS))


def _source_version(source: SourceRecord) -> str:
    return _digest(source.updated_at, source.permission, source.term, source.content_excerpt,
                   source.course_id, source.school, source.url, source.link_status, source.claim_review)


def _audit(db: Session, job: AIReviewJob, event: str, actor_id: int | None = None) -> None:
    db.add(OperationLog(actor_id=actor_id, action=f"ai_review.{event}", target_type="experience",
                        target_id=str(job.experience_id), result=job.state, details={
                            "job_id": job.id, "revision": job.revision, "attempts": job.attempts,
                            "reason": job.reason, "policy_version": job.policy_version,
                        }))


def enqueue_confirmed(db: Session, exp: Experience, actor_id: int | None) -> None:
    # Called inside the existing confirmation or supplement transaction under the catalog lock.
    if not (pilot_enabled() and exp.demo_data and exp.publication_authorized_at):
        return
    exp.ai_review_revision += 1
    job = AIReviewJob(experience_id=exp.id, revision=exp.ai_review_revision,
                      submission_version=_submission_version(exp), policy_version=(
                          (MIXED_POLICY if settings.ai_review_mixed else VERIFICATION_POLICY_VERSION)
                          if settings.ai_review_verify_glm else POLICY_VERSION
                      ))
    db.add(job)
    db.flush()
    _audit(db, job, "queued", actor_id)


def _transition(db: Session, job: AIReviewJob, state: str, reason: str | None = None) -> None:
    job.state = state
    job.reason = reason
    job.lease_token = None
    job.lease_until = None
    job.finished_at = None if state == "queued" else utcnow()
    _audit(db, job, "retry" if state == "queued" else state)


def enroll_fixture(experience_id: int) -> bool:
    if not pilot_enabled():
        return False
    with SessionLocal.begin() as db:
        lock_catalog(db)
        exp = db.get(Experience, experience_id)
        if (not exp or exp.status != "pending_review" or not exp.confirmed or not exp.demo_data
                or not exp.publication_authorized_at or not exp.course.active or exp.ai_review_revision):
            return False
        enqueue_confirmed(db, exp, None)
        return True


def _due_jobs():
    now = utcnow()
    return select(AIReviewJob).where(
        AIReviewJob.policy_version.in_(SUPPORTED_POLICIES),
        or_(and_(AIReviewJob.state == "queued", AIReviewJob.available_at <= now),
            and_(AIReviewJob.state == "running", AIReviewJob.lease_until <= now)),
    ).order_by(AIReviewJob.available_at, AIReviewJob.id).limit(1)


def _claim() -> Lease | None:
    with SessionLocal() as db:
        if db.scalar(_due_jobs().with_only_columns(AIReviewJob.id)) is None:
            return None
    with SessionLocal.begin() as db:
        lock_catalog(db)
        job = db.scalar(_due_jobs())
        if job is None:
            return None
        if job.state == "running":
            expired_attempts = job.attempts >= MAX_ATTEMPTS
            _transition(db, job, "failed" if expired_attempts else "queued", "lease_expired")
            if expired_attempts:
                return None
        job.state = "running"
        job.reason = None
        job.attempts += 1
        job.lease_token = uuid4().hex
        seconds = {MIXED_POLICY: 180, VERIFICATION_POLICY_VERSION: VERIFICATION_LEASE_SECONDS}.get(
            job.policy_version, LEASE_SECONDS,
        )
        job.lease_until = utcnow() + timedelta(seconds=seconds)
        _audit(db, job, "started")
        return Lease(job.id, job.lease_token, job.policy_version)


def _leased_job(db: Session, lease: Lease) -> AIReviewJob | None:
    return db.scalar(select(AIReviewJob).where(
        AIReviewJob.id == lease.job_id, AIReviewJob.state == "running",
        AIReviewJob.lease_token == lease.token, AIReviewJob.lease_until > utcnow(),
    ))


def _matches_submission(job: AIReviewJob, exp: Experience | None) -> bool:
    return bool(exp and exp.demo_data and exp.confirmed and exp.publication_authorized_at
                and exp.ai_review_revision == job.revision and exp.course and exp.course.active
                and _submission_version(exp) == job.submission_version)


def _source_rows(db: Session, exp: Experience):
    return select(SourceRecord).where(
        *ai_evidence_filters(), SourceRecord.demo_data.is_(True),
        SourceRecord.course_id == exp.course_id, SourceRecord.school == exp.course.school,
        or_(SourceRecord.experience_id.is_(None), SourceRecord.experience.has(
            and_(Experience.id != exp.id, Experience.demo_data.is_(True), Experience.course_id == exp.course_id)
        )),
    )


def _scope(source: SourceRecord, term: str) -> str:
    if known_term(term) and comparison_text(source.term) == comparison_text(term):
        return "same_term"
    scope = source_scope(source)
    if scope and scope[1] == "general_advice":
        return "general_advice"
    return "historical" if known_term(source.term) else "unknown"


def _candidates(db: Session, exp: Experience) -> tuple[Candidate, ...]:
    words = tokenize(exp.raw_text)
    ranked: list[tuple[int, Candidate]] = []
    rows = db.scalars(_source_rows(db, exp).order_by(SourceRecord.id).limit(SCAN_LIMIT)).all()
    for source in rows:
        if privacy_warnings(source.content_excerpt) or privacy_warnings(source.term):
            continue
        passages = (part.strip() for part in re.split(r"[。！？!?；;\n]+", source.content_excerpt[:3000]))
        best = max(((len(words & tokenize(part)), part[:240]) for part in passages if len(part) >= 8),
                   key=lambda item: item[0], default=(0, ""))
        if best[0] > 0:
            ranked.append((best[0], Candidate(source.id, _source_version(source), _scope(source, exp.term), best[1])))
    ranked.sort(key=lambda item: (-item[0], item[1].source_id))
    return tuple(candidate for _, candidate in ranked[:SOURCE_LIMIT])


def _snapshot(request: ReviewInput | None) -> list[dict]:
    if request is None:
        return []
    return list({
        (entry.source_id, entry.version): {"source_id": entry.source_id, "version": entry.version, "scope": entry.scope}
        for entry in request.candidates
    }.values())


def _evidence_version(db: Session, source: SourceRecord, policy: str) -> str | None:
    if policy == MIXED_POLICY and (privacy_risk(source.content_excerpt) or privacy_risk(source.term)):
        return None
    version = _source_version(source)
    if policy in CLAIM_POLICIES and source.url:
        proof = current_permission_evidence(db, source)
        return _digest(version, proof.id) if proof else None
    return version


def _current_sources(db: Session, exp: Experience, snapshot: list[dict], policy: str) -> dict[int, SourceRecord]:
    if not snapshot:
        return {}
    expected = {entry["source_id"]: entry["version"] for entry in snapshot}
    rows = db.scalars(_source_rows(db, exp).where(SourceRecord.id.in_(expected)))
    return {row.id: row for row in rows if _evidence_version(db, row, policy) == expected[row.id]
            and not privacy_warnings(row.content_excerpt) and not privacy_warnings(row.term)}


def _prepare(lease: Lease) -> tuple[str, ReviewInput | None]:
    with SessionLocal.begin() as db:
        job = _leased_job(db, lease)
        if job is None:
            return "submission_changed", None
        exp = db.get(Experience, job.experience_id)
        if not _matches_submission(job, exp) or exp.status != "pending_review":
            return "submission_changed", None
        fields = [getattr(exp, field) for field in FIELDS]
        check_privacy = privacy_risk if job.policy_version == MIXED_POLICY else privacy_warnings
        if any(check_privacy(value) for value in (exp.raw_text, exp.term, *fields)):
            return "privacy", None
        if job.policy_version in CLAIM_POLICIES:
            return "ready", ReviewInput(exp.raw_text, ())
        if not any(value.strip() not in {"", UNKNOWN} for value in fields):
            return "missing_details", None
        return "ready", ReviewInput(exp.raw_text, _candidates(db, exp))


def _dispatch_state(lease: Lease, request: ReviewInput) -> str:
    with SessionLocal() as db:
        job = _leased_job(db, lease)
        if job is None:
            return "submission_changed"
        exp = db.get(Experience, job.experience_id)
        if not _matches_submission(job, exp) or exp.status != "pending_review":
            return "submission_changed"
        snapshot = _snapshot(request)
        if len(_current_sources(db, exp, snapshot, job.policy_version)) != len(snapshot):
            return "evidence_changed"
        return "ready"


async def mock_provider(request: ReviewInput) -> object:
    """An in-process provider stub. A matching literal is only an observation."""
    return {"findings": [
        {"category": "text_overlap", "source_id": candidate.source_id,
         "submission_quote": candidate.passage, "evidence_quote": candidate.passage}
        for candidate in request.candidates if candidate.passage in request.text
    ]}


def _span(text: str, quote: str) -> list[int]:
    start = text.find(quote)
    if start < 0 or not quote.strip() or privacy_warnings(quote):
        raise ValueError("unsupported excerpt")
    return [start, start + len(quote)]


def _validate(output: object, request: ReviewInput) -> list[dict]:
    returned = ReviewOutput.model_validate(output)
    candidates = {entry.source_id: entry for entry in request.candidates}
    findings = []
    seen_ids = set()
    for finding in returned.findings:
        candidate = candidates.get(finding.source_id)
        if (candidate is None or candidate.source_id in seen_ids
                or finding.submission_quote != finding.evidence_quote
                or finding.evidence_quote not in candidate.passage):
            raise ValueError("invalid finding reference")
        seen_ids.add(candidate.source_id)
        findings.append({
            "category": finding.category, "source_id": candidate.source_id,
            "submission_span": _span(request.text, finding.submission_quote),
            "evidence_quote": finding.evidence_quote,
        })
    return findings


def _finish(
    lease: Lease, outcome: str, request: ReviewInput | None, findings: list[dict],
    claim_payload: dict | None = None, *, require_llm_approval: bool = False,
) -> None:
    with SessionLocal.begin() as db:
        lock_catalog(db)
        job = _leased_job(db, lease)
        if job is None:
            return
        exp = db.get(Experience, job.experience_id)
        if not _matches_submission(job, exp) or exp.status != "pending_review":
            _transition(db, job, "superseded", "submission_changed")
            return
        if outcome in {"submission_changed", "evidence_changed"}:
            _transition(db, job, "superseded", outcome)
            return
        if outcome in {"provider_timeout", "provider_error", "invalid_output"}:
            if job.attempts < MAX_ATTEMPTS:
                job.available_at = utcnow() + timedelta(seconds=2 ** job.attempts)
                _transition(db, job, "queued", outcome)
            else:
                _transition(db, job, "failed", outcome)
            return
        snapshot = _snapshot(request)
        current = _current_sources(db, exp, snapshot, job.policy_version)
        if len(current) != len(snapshot):
            _transition(db, job, "superseded", "evidence_changed")
            return
        if outcome == "verification_retry":
            failure = claim_payload["verification"]["reason"]
            delay = max(2 ** job.attempts + (random() if require_llm_approval else 0),
                        claim_payload["verification"].pop("retry_delay", 0))
            if job.attempts < MAX_ATTEMPTS and utcnow() + timedelta(seconds=delay) <= job.created_at + timedelta(hours=1):
                job.available_at = utcnow() + timedelta(seconds=delay)
                _transition(db, job, "queued", failure)
                return
            outcome = "verification_unavailable"
        elif outcome == "verification_finished":
            verification = claim_payload["verification"]
            assess(claim_payload["claims"], verification.pop("judgments"), verification.pop("omitted"), current)
        for finding in findings:
            source = current[finding["source_id"]]
            finding["evidence_span"] = _span(source.content_excerpt, finding.pop("evidence_quote"))
        assessment, severity, recommendation = {
            "privacy": ("suspected_risk", "high", "request_revision"),
            "missing_details": ("insufficient", "undetermined", "request_evidence"),
            "insufficient": ("insufficient", "undetermined", "request_evidence"),
            "text_overlap": ("observed", "undetermined", "continue_manual_review"),
            "claims_ready": ("candidates_retrieved", "undetermined", "continue_manual_review"),
            "verification_finished": ("evidence_reviewed", "undetermined", "continue_manual_review"),
            "verification_unavailable": ("candidates_retrieved", "undetermined", "continue_manual_review"),
            "no_eligible_evidence": ("insufficient", "undetermined", "continue_manual_review"),
            "no_claims": ("insufficient", "undetermined", "continue_manual_review"),
        }[outcome]
        if require_llm_approval and claim_payload is not None:
            claim_payload["provider_attempts"] = [
                {"stage": attempt.stage, "provider": attempt.provider, "model": attempt.model,
                 "identity": attempt.model_identity, "outcome": attempt.outcome or "unconfirmed",
                 "http_status": attempt.http_status, "retry_after_seconds": attempt.retry_after_seconds,
                 "cost_micro_cny": attempt.cost_micro_cny}
                for attempt in db.scalars(select(LLMAttempt).where(LLMAttempt.job_id == job.id).order_by(LLMAttempt.id))
            ]
        model_version = claim_payload.get('extractor_version', EXTRACTOR_VERSION) if claim_payload else None
        if job.policy_version == LEGACY_POLICY_VERSION and snapshot:
            model_version = MODEL_VERSION
        report = AIReviewReport(job_id=job.id, assessment=assessment, reason=outcome, severity=severity,
                                recommendation=recommendation, model_version=model_version, claim_payload=claim_payload,
                                snapshot=snapshot, findings=findings)
        db.add(report)
        if job.policy_version in {VERIFICATION_POLICY_VERSION, MIXED_POLICY}:
            db.flush()
            decision = decide(db, exp, claim_payload, current)
            mode = settings.ai_review_action_mode
            if (require_llm_approval and mode == "synthetic" and decision.action != "hold"
                    and not _publication_profile_approved(job.policy_version, claim_payload)):
                mode = "recommend"
                if claim_payload is not None:
                    claim_payload["execution_block"] = "provider_not_approved"
            apply_decision(db, exp, report, decision, mode)
        checkpoint = db.get(AIReviewCheckpoint, job.id) if job.policy_version == MIXED_POLICY else None
        if checkpoint:
            db.delete(checkpoint)
        _transition(db, job, "completed", outcome)


def _publication_profile_approved(policy: str, payload: dict) -> bool:
    primary, _ = llm.profiles()
    if not primary or not primary.revision or llm.settings.llm_review_approved_primary != primary.identity:
        return False
    stages = payload.get("provider_stages", {})
    required = {"verification"}
    if policy == MIXED_POLICY:
        required = {"extraction", "quality"} | {
            f"batch_{index}" for index in range(1, payload["verification"]["batches"] + 1)
        }
    return set(stages) == required and all(
        value["identity"] == primary.identity and value["reported_model"] in {primary.model, primary.revision}
        for value in stages.values()
    )


async def _run_provider(provider: Provider, request: ReviewInput) -> tuple[str, list[dict]]:
    try:
        output = await asyncio.wait_for(provider(request), timeout=PROVIDER_TIMEOUT_SECONDS)
    except TimeoutError:
        return "provider_timeout", []
    except Exception:
        # Do not persist provider messages, payloads or tracebacks.
        return "provider_error", []
    try:
        findings = _validate(output, request)
    except ValueError:
        return "invalid_output", []
    return ("text_overlap" if findings else "insufficient"), findings


def _claim_candidates(lease: Lease, request: ReviewInput, output: object) -> tuple[dict, ClaimGroups] | None:
    with SessionLocal() as db:
        job = _leased_job(db, lease)
        if job is None:
            return None
        exp = db.get(Experience, job.experience_id)
        if not _matches_submission(job, exp) or exp.status != "pending_review":
            return None
        if job.policy_version == MIXED_POLICY:
            payload = validate_extraction(output, request.text, school=exp.course.school,
                                          course_id=exp.course_id, term=exp.term)
            payload["course_name"] = exp.course.name
        else:
            payload = validate_claims(output, request.text, school=exp.course.school,
                                      course_id=exp.course_id, submission_term=exp.term)
        sources = db.scalars(_source_rows(db, exp).order_by(SourceRecord.id).execution_options(yield_per=64))
        groups = shortlist(request.text, payload["claims"], sources,
                           lambda source: _evidence_version(db, source, job.policy_version))
        return payload, groups


async def _rerank_claim_groups(
    lease: Lease, request: ReviewInput, groups: ClaimGroups, payload: dict, embedder: ClaimEmbedder,
) -> tuple[str, ClaimGroups, bool]:
    ranked = {}
    used_embeddings = False
    for claim in payload["claims"]:
        query = request.text[slice(*claim["span"])]
        ranked[claim["id"]] = {}
        for bucket, candidates in groups.get(claim["id"], {}).items():
            state = _dispatch_state(lease, replace(request, candidates=tuple(candidates)))
            if state != "ready":
                return state, groups, False
            order, reranked = await rerank(query, candidates, embedder)
            ranked[claim["id"]][bucket] = order
            used_embeddings |= reranked
    return "ready", ranked, used_embeddings


def _unavailable_mixed(failure: dict, *, truncated: bool = False) -> dict:
    return {"schema_version": 2, "claims": [], "truncated": truncated, "extractor_version": MIXED_VERSION,
            "verification": {"state": "unavailable", **failure}}


async def _run_structured(
    lease: Lease, request: ReviewInput, provider: ClaimProvider, embedder: Embedder | None,
    embedding_provider: OllamaEmbeddings | None, mixed_extractor: MixedProvider | None = None,
) -> tuple[str, ReviewInput, dict | None]:
    mixed = lease.policy_version == MIXED_POLICY
    if mixed:
        items = [{key: value for key, value in row.items() if key not in {"span", "context_span"}}
                 for row in segments(request.text)]
        if mixed_extractor is None or len(request.text) > MAX_TEXT or len(items) > MAX_CLAIMS:
            reason = "verification_disabled" if mixed_extractor is None else "extraction_budget"
            return "verification_unavailable", request, _unavailable_mixed({"reason": reason}, truncated=True)
        prepared, failure, provenance = await _review_call(
            lease, request, "extraction", mixed_extractor, {"segments": items},
            lambda value: _claim_candidates(lease, request, value),
        )
        if failure:
            return _failure_outcome(failure), request, _unavailable_mixed(failure)
        if prepared is not None and provenance:
            prepared[0]["provider_stages"] = {"extraction": provenance}
    else:
        try:
            output = await asyncio.wait_for(provider(request.text), timeout=PROVIDER_TIMEOUT_SECONDS)
        except TimeoutError:
            return "provider_timeout", request, None
        except Exception:
            return "provider_error", request, None
        try:
            prepared = _claim_candidates(lease, request, output)
        except ValueError:
            return "invalid_output", request, None
    if prepared is None:
        return "submission_changed", request, None
    payload, groups = prepared
    local_embeddings = embedding_provider.for_job() if embedding_provider is not None else None
    claim_embedder = adapt_embedder(embedder) if embedder is not None else local_embeddings
    used_embeddings = False
    if claim_embedder is not None:
        timeout = settings.embedding_timeout_seconds if local_embeddings is not None else PROVIDER_TIMEOUT_SECONDS
        try:
            async with asyncio.timeout(timeout):
                state, groups, used_embeddings = await _rerank_claim_groups(
                    lease, request, groups, payload, claim_embedder,
                )
        except TimeoutError:
            state = "ready"
        if state != "ready":
            return state, request, None
        compared = tuple(item for buckets in groups.values() for group in buckets.values() for item in group)
        state = _dispatch_state(lease, replace(request, candidates=compared))
        if state != "ready":
            return state, request, None
    selected = []
    for claim in payload["claims"]:
        candidates = [item for group in groups.get(claim["id"], {}).values()
                      for item in group[:RESULTS_PER_GROUP]]
        claim["evidence"] = [item.reference() for item in candidates]
        if claim["scope"]["type"] in {"term_specific", "general_advice"}:
            claim["retrieval_status"] = "candidates_found" if candidates else "no_eligible_evidence"
        else:
            claim["retrieval_status"] = "not_compared"
        selected.extend(candidates)

    if mixed:
        status, duplicates = _duplicate_candidates(lease, request)
        if status != "ready":
            return status, request, None
        if claim_embedder is not None and duplicates:
            status = _dispatch_state(lease, replace(request, candidates=tuple(duplicates)))
            if status != "ready":
                return status, request, None
            try:
                duplicates, _ = await asyncio.wait_for(rerank(request.text, duplicates, claim_embedder), timeout=3)
            except TimeoutError:
                pass
        selected.extend(duplicates[:MAX_DUPLICATE_CANDIDATES])
    payload["retrieval_version"] = "claim-hybrid-v1" if used_embeddings else "claim-lexical-v1"
    if used_embeddings and embedder is None and local_embeddings is not None:
        payload["embedding"] = {"provider": "ollama", "model": embedding_provider.model,
                                "digest": local_embeddings.model_digest, "dimensions": embedding_provider.dimensions}
    outcome = "no_claims" if not payload["claims"] else "claims_ready" if selected else "no_eligible_evidence"
    return outcome, replace(request, candidates=tuple(selected)), payload


def _build_verification_input(lease: Lease, request: ReviewInput, payload: dict):
    with SessionLocal() as db:
        job = _leased_job(db, lease)
        if job is None:
            return "submission_changed", None
        exp = db.get(Experience, job.experience_id)
        if not _matches_submission(job, exp) or exp.status != "pending_review":
            return "submission_changed", None
        snapshot = _snapshot(request)
        sources = _current_sources(db, exp, snapshot, job.policy_version)
        if len(sources) != len(snapshot):
            return "evidence_changed", None
        return "ready", build_input(payload["claims"], request.text, request.candidates, sources)


async def _verify(
    lease: Lease, request: ReviewInput, payload: dict, verifier: VerificationProvider | None,
) -> str:
    state, bundle = _build_verification_input(lease, request, payload)
    if state != "ready":
        return state
    verification = {"version": VERIFIER_VERSION, "model": None}
    payload["verification"] = verification
    if not bundle.passages:
        verification.update(state="completed", judgments={}, omitted=[])
        return "verification_finished"
    if verifier is None:
        verification.update(state="unavailable", reason="verification_disabled")
        return "verification_unavailable"
    judgments, failure, provenance = await _review_call(
        lease, request, "verification", verifier, bundle.request, lambda output: validate_output(output, bundle),
    )
    if failure:
        outcome = _failure_outcome(failure)
        verification.update(state="unavailable", **failure)
        return outcome
    verification["model"] = provenance["model"] if provenance else "mock"
    if provenance:
        payload["provider_stages"] = {"verification": provenance}
    verification.update(state="completed", judgments=judgments, omitted=list(bundle.omitted))
    return "verification_finished"


def _duplicate_candidates(lease: Lease, request: ReviewInput):
    with SessionLocal() as db:
        job = _leased_job(db, lease)
        exp = db.get(Experience, job.experience_id) if job else None
        if not job or not _matches_submission(job, exp) or exp.status != "pending_review":
            return "submission_changed", []
        words = tokenize(request.text)
        ranked = []
        for source in db.scalars(_source_rows(db, exp).order_by(SourceRecord.id).limit(200)):
            excerpt = (source.content_excerpt or "")[:450].strip()
            if not excerpt or privacy_risk(source.content_excerpt):
                continue
            overlap = len(words & tokenize(excerpt))
            version = _evidence_version(db, source, job.policy_version)
            if overlap and version:
                start = source.content_excerpt.index(excerpt)
                end = start + len(excerpt)
                ranked.append(ClaimPassage(source.id, version, "duplicate_check", excerpt, start, end,
                                           source.term, (start, end), False, overlap / len(words)))
        ranked.sort(key=lambda item: (-item.lexical, item.source_id))
        return "ready", ranked[:DUPLICATE_SHORTLIST]


def _load_checkpoint(lease: Lease, request: ReviewInput):
    with SessionLocal() as db:
        checkpoint = db.get(AIReviewCheckpoint, lease.job_id)
        if checkpoint is None:
            return "ready", None
        job = _leased_job(db, lease)
        exp = db.get(Experience, job.experience_id) if job else None
        if not job or not _matches_submission(job, exp) or exp.status != "pending_review":
            return "submission_changed", None
        plan = checkpoint.plan
        sources = _current_sources(db, exp, plan["snapshot"], job.policy_version)
        if len(sources) != len(plan["snapshot"]):
            return "evidence_changed", None
        versions = {entry["source_id"]: entry["version"] for entry in plan["snapshot"]}
        candidates = tuple(
            ClaimPassage(row["source_id"], versions[row["source_id"]], row["bucket"],
                         sources[row["source_id"]].content_excerpt[slice(*row["span"])], *row["span"],
                         row["term"], tuple(row["context_span"]), row["offering_restricted"], 0)
            for row in plan["candidates"]
        )
        return "ready", (replace(request, candidates=candidates), plan["payload"])


def _checkpoint(lease: Lease, request: ReviewInput, payload: dict, *, result=None, provenance=None):
    """Fence progress with the same lease, submission and permission checks used for publication."""
    with SessionLocal.begin() as db:
        lock_catalog(db)
        job = _leased_job(db, lease)
        exp = db.get(Experience, job.experience_id) if job else None
        if not job or not _matches_submission(job, exp) or exp.status != "pending_review":
            return "submission_changed", {}, {}
        snapshot = _snapshot(request)
        sources = _current_sources(db, exp, snapshot, job.policy_version)
        if len(sources) != len(snapshot):
            return "evidence_changed", {}, {}
        checkpoint = db.get(AIReviewCheckpoint, job.id)
        if checkpoint is None:
            checkpoint = AIReviewCheckpoint(job_id=job.id, plan={
                "snapshot": snapshot, "payload": payload,
                "candidates": [item.reference() for item in request.candidates],
            }, completed={})
            db.add(checkpoint)
        if result is not None:
            key, value = result
            checkpoint.completed = {**checkpoint.completed, key: value}
            if provenance:
                checkpoint.completed = {**checkpoint.completed, f"llm_{key}": provenance}
            # A later batch gets its own retry allowance. A crash without progress consumes an attempt.
            job.attempts = 1
        return "ready", sources, checkpoint.completed


def _failure_outcome(failure: dict) -> str:
    if failure["reason"] in {"submission_changed", "evidence_changed"}:
        return failure["reason"]
    return "verification_retry" if failure.pop("retry", True) else "verification_unavailable"


async def _review_call(lease, request, stage, provider, value, validator):
    token = llm.review_dispatch.set(llm.ReviewDispatch(lease.job_id, stage, lambda: _dispatch_state(lease, request)))
    try:
        output = await asyncio.wait_for(provider(value), timeout=VERIFICATION_TIMEOUT)
        if isinstance(output, llm.Structured):
            return validator(output.value), {}, output.provenance
        return validator(output), {}, None
    except llm.Unavailable as exc:
        failure = {"reason": exc.reason, "retry": exc.retry}
        if exc.delay:
            failure["retry_delay"] = exc.delay
    except TimeoutError:
        failure = {"reason": "verification_timeout"}
    except HTTPStatusError as error:
        response = error.response
        failure = {"reason": "verification_rate_limited" if response.status_code == 429 else "verification_error"}
        delay = response.headers.get("Retry-After", "")
        if response.status_code == 429 and delay.isdecimal() and len(delay) <= 3:
            failure["retry_delay"] = min(int(delay), 60)
    except ValueError:
        failure = {"reason": "verification_invalid_output"}
    except Exception:
        failure = {"reason": "verification_error"}
    finally:
        llm.review_dispatch.reset(token)
    return None, failure, None


def _quality_request(payload: dict, request: ReviewInput):
    duplicate_candidates = [item for item in request.candidates if item.scope == "duplicate_check"]
    # Include the highest-ranked direct supporting candidates so a two-origin decision can be challenged.
    seen = {item.source_id for item in duplicate_candidates}
    for item in request.candidates:
        if item.scope == "same_term" and item.source_id not in seen and len(duplicate_candidates) < 12:
            duplicate_candidates.append(item)
            seen.add(item.source_id)
    candidates = {f"d{index}": item.source_id for index, item in enumerate(duplicate_candidates, 1)}
    value = {"course": payload["course_name"], "claims": [
        {"claim_id": claim["id"], "kind": claim["kind"], "text": request.text[slice(*claim["span"])]}
        for claim in payload["claims"]
    ], "check_claim_ids": [claim["id"] for claim in payload["claims"] if claim["kind"] in {"advice", "subjective"}],
        "similarity_candidates": [
            {"evidence_id": key, "text": item.passage} for key, item in zip(candidates, duplicate_candidates, strict=True)
        ]}
    return value, candidates


def _comparison_chars(text: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKC", text).casefold() if char.isalnum())


async def _verify_mixed(
    lease: Lease, request: ReviewInput, payload: dict, verifier: VerificationProvider | None,
    quality: MixedProvider | None,
) -> str:
    verification = {"version": MIXED_VERSION, "state": "unavailable"}
    if not payload["coverage"]["complete"]:
        payload["verification"] = {**verification, "reason": "extraction_coverage"}
        return "verification_unavailable"
    status, sources, done = _checkpoint(lease, request, payload)
    if status != "ready":
        return status
    stages = payload.setdefault("provider_stages", {})
    stages.update({key.removeprefix("llm_"): value for key, value in done.items() if key.startswith("llm_")})
    batches = factual_batches(payload["claims"], request.text, request.candidates, sources)
    if batches is None:
        payload["verification"] = {**verification, "reason": "verification_budget"}
        return "verification_unavailable"
    if (batches and verifier is None) or quality is None:
        payload["verification"] = {**verification, "reason": "verification_disabled"}
        return "verification_unavailable"
    for index, bundle in enumerate(batches, 1):
        key = f"batch_{index}"
        if key in done:
            continue
        status = _dispatch_state(lease, request)
        if status != "ready":
            return status
        result, failure, provenance = await _review_call(
            lease, request, key, verifier, bundle.request, lambda output: validate_output(output, bundle),
        )
        if failure:
            outcome = _failure_outcome(failure)
            payload["verification"] = {**verification, **failure}
            return outcome
        status, _, done = _checkpoint(lease, request, payload, result=(key, result), provenance=provenance)
        if status != "ready":
            return status
        if provenance:
            stages[key] = provenance
    quality_key = "quality"
    if quality_key not in done:
        status = _dispatch_state(lease, request)
        if status != "ready":
            return status
        value, candidates = _quality_request(payload, request)
        result, failure, provenance = await _review_call(
            lease, request, quality_key, quality, value, lambda output: validate_quality(output, payload["claims"], candidates),
        )
        if failure:
            outcome = _failure_outcome(failure)
            payload["verification"] = {**verification, **failure}
            return outcome
        submission = _comparison_chars(request.text)
        if len(submission) >= 24:
            result["reposts"].extend([item.source_id] for item in request.candidates
                                    if item.scope == "duplicate_check"
                                    and submission in _comparison_chars(item.passage))
        status, _, done = _checkpoint(lease, request, payload, result=(quality_key, result), provenance=provenance)
        if status != "ready":
            return status
    judgments = {int(key): rows for index in range(1, len(batches) + 1)
                 for key, rows in done[f"batch_{index}"].items()}
    payload["quality"] = done[quality_key]
    if "llm_quality" in done:
        stages["quality"] = done["llm_quality"]
    models = {entry["model"] for entry in stages.values()}
    payload["verification"] = {"version": MIXED_VERSION, "state": "completed", "batches": len(batches),
                               "model": next(iter(models)) if len(models) == 1 else ("mixed" if models else "mock"),
                               "judgments": judgments, "omitted": []}
    return "verification_finished"


async def process_one(
    provider: Provider = mock_provider, *, claim_provider: ClaimProvider = mock_claim_provider,
    embedder: Embedder | None = None, embedding_provider: OllamaEmbeddings | None = None,
    verifier: VerificationProvider | None = None, mixed_extractor: MixedProvider | None = None,
    mixed_quality: MixedProvider | None = None, require_llm_approval: bool = False,
) -> bool:
    if not pilot_enabled():
        return False
    reconcile_publications(SessionLocal)
    lease = _claim()
    if lease is None:
        return False
    outcome, request = _prepare(lease)
    findings: list[dict] = []
    claim_payload = None
    if request is not None:
        outcome = _dispatch_state(lease, request)
        if outcome == "ready":
            if lease.policy_version == MIXED_POLICY:
                resume, prepared = _load_checkpoint(lease, request)
                if resume != "ready":
                    outcome = resume
                elif prepared is not None:
                    request, claim_payload = prepared
                    outcome = "claims_ready"
                else:
                    outcome, request, claim_payload = await _run_structured(
                        lease, request, claim_provider, embedder, embedding_provider, mixed_extractor,
                    )
            elif lease.policy_version in CLAIM_POLICIES:
                outcome, request, claim_payload = await _run_structured(
                    lease, request, claim_provider, embedder, embedding_provider,
                )
            elif request.candidates:
                outcome, findings = await _run_provider(provider, request)
            else:
                outcome = "insufficient"
    if lease.policy_version == VERIFICATION_POLICY_VERSION and claim_payload is not None:
        outcome = await _verify(lease, request, claim_payload, verifier)
    elif lease.policy_version == MIXED_POLICY:
        if claim_payload is not None and outcome in {"claims_ready", "no_eligible_evidence", "no_claims"}:
            outcome = await _verify_mixed(lease, request, claim_payload, verifier, mixed_quality)
        elif outcome == "privacy":
            claim_payload = _unavailable_mixed({"reason": "privacy"})
    _finish(lease, outcome, request, findings, claim_payload, require_llm_approval=require_llm_approval)
    return True


def read_review(db: Session, exp: Experience, *, include_report: bool) -> dict:
    job = db.scalar(select(AIReviewJob).options(joinedload(AIReviewJob.report)).where(
        AIReviewJob.experience_id == exp.id, AIReviewJob.revision == exp.ai_review_revision,
        AIReviewJob.policy_version.in_(SUPPORTED_POLICIES),
    ).order_by(AIReviewJob.id.desc()).limit(1))
    if job is None:
        return {"state": "not_enrolled"}
    state, reason = job.state, job.reason
    report = job.report
    evidence = None
    if not _matches_submission(job, exp) or exp.status in {"draft", "withdrawn", "returned", "rejected"}:
        state, reason = "superseded", "submission_changed"
    elif state in {"queued", "running"} and exp.status != "pending_review":
        state, reason = "superseded", "submission_changed"
    elif report is not None:
        evidence = _current_sources(db, exp, report.snapshot, job.policy_version)
        if len(evidence) != len(report.snapshot):
            state, reason = "superseded", "evidence_changed"
    result = {"state": state, "reason": reason if state == "superseded" else None, "revision": job.revision}
    if (not include_report and state == "completed" and report is not None
            and job.policy_version == MIXED_POLICY and report.claim_payload is not None):
        result["contributor_review"] = _contributor_claims(db, report.claim_payload, exp.raw_text)
    if include_report:
        result.update(job_id=job.id, attempts=job.attempts, reason=reason, policy_version=job.policy_version)
        if state == "completed" and report is not None:
            snapshots = {entry["source_id"]: entry["scope"] for entry in report.snapshot}
            result["report"] = {
                "id": report.id, "assessment": report.assessment, "reason": report.reason,
                "severity": report.severity, "recommendation": report.recommendation,
                "model_version": report.model_version, "created_at": report.created_at.isoformat(),
                "findings": [
                    {"category": finding["category"], "source_id": finding["source_id"],
                     "scope": snapshots[finding["source_id"]],
                     "submission_quote": exp.raw_text[slice(*finding["submission_span"])],
                     "evidence_quote": evidence[finding["source_id"]].content_excerpt[slice(*finding["evidence_span"])]}
                    for finding in report.findings
                ],
            }
            if report.claim_payload is not None:
                result["report"]["claim_review"] = _read_claims(report.claim_payload, exp.raw_text, evidence)
    return result


def _unresolved_quotes(payload: dict, text: str) -> list[str]:
    return [text[slice(*span)] for span in payload.get("coverage", {}).get("unresolved_spans", [])]


def _contributor_claims(db: Session, payload: dict, text: str) -> dict:
    claims = []
    relevant = {row["source_id"] for claim in payload["claims"]
                for row in claim.get("verification", {}).get("judgments", [])
                if row["stance"] in {"supports", "contradicts"}}
    public_ids = set(db.scalars(select(SourceRecord.id).where(
        SourceRecord.id.in_(relevant), *public_source_filters(),
    ))) if relevant else set()
    decision = payload.get("decision", {})
    result = {
        "decision": {key: decision[key] for key in ("action", "reason", "executed") if key in decision},
        "claims": claims, "unresolved_quotes": _unresolved_quotes(payload, text),
        "truncated": payload["truncated"],
    }
    for saved in payload["claims"]:
        links = {(row["source_id"], row["stance"])
                 for row in saved.get("verification", {}).get("judgments", [])
                 if row["source_id"] in public_ids and row["stance"] in {"supports", "contradicts"}}
        verification = saved.get("verification", {})
        claims.append({
            "id": saved["id"], "kind": saved["kind"], "category": saved["category"],
            "quote": text[slice(*saved["span"])],
            "verdict": verification.get("verdict") if saved["kind"] == "fact" else None,
            "reason": verification.get("reason") if saved["kind"] == "fact" else None,
            "quality_status": _quality_status(payload, saved),
            "supplement_requested": saved["id"] in decision.get("requested_claim_ids", []),
            "public_sources": [{"id": key, "stance": stance} for key, stance in sorted(links)],
        })
    return result


def _quality_status(payload: dict, claim: dict) -> str | None:
    if payload.get("schema_version") != 2 or claim["kind"] not in {"subjective", "advice"}:
        return None
    check = payload.get("quality", {}).get("checks", {}).get(str(claim["id"]))
    if not check:
        return "pending"
    if check["risk"] or check["embedded_fact"] or not check["relevant"]:
        return "revision"
    return "revision" if claim["kind"] == "advice" and not check["actionable"] else "passed"


def _read_claims(payload: dict, text: str, sources: dict[int, SourceRecord]) -> dict:
    claims = []
    for saved in payload["claims"]:
        claim = {key: saved[key] for key in ("id", "category", "kind", "scope", "retrieval_status")}
        claim["quote"] = text[slice(*saved["span"])]
        context = text[slice(*saved["context_span"])]
        claim["context"] = context if context != claim["quote"] else None
        claim["evidence"] = [
            {"source_id": link["source_id"], "bucket": link["bucket"], "term": link["term"],
             "quote": sources[link["source_id"]].content_excerpt[slice(*link["span"])],
             "context": sources[link["source_id"]].content_excerpt[slice(*link["context_span"])],
             "offering_restricted": link["offering_restricted"]}
            for link in saved["evidence"]
        ]
        claim["quality_status"] = _quality_status(payload, saved)
        if "verification" in saved:
            verification = saved["verification"]
            claim["verification"] = {**verification, "judgments": [
                {**row, "quote": sources[row["source_id"]].content_excerpt[slice(*row["span"])]
                 if row["span"] else None}
                for row in verification["judgments"]
            ]}
        claims.append(claim)
    return {**payload, "claims": claims, "unresolved_quotes": _unresolved_quotes(payload, text)}
