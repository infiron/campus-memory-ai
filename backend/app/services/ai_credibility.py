"""Reviewer-confirmed AI-5 candidates for synthetic experiences."""

from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from ..config import settings
from ..course_management import lock_catalog
from ..models import AIClaimScoreReview, AIPublication, AIReviewJob, Experience, OperationLog, SourceRecord, User
from . import ai_review
from .ai_review_claims import canonical_term
from .claim_review import independent_groups, reviewed_official_fact, score_eligibility_reason, source_scope
from .input_policy import privacy_warnings
from .scoring import DEFAULT_WEIGHTS, _agreement_points, _weighted_total, get_score_config, score_source

POLICY_VERSION = "synthetic-credibility-v1"
PositiveId = Annotated[int, Field(gt=0, le=2**63 - 1)]


class ClaimScoreInput(BaseModel):
    model_config = ConfigDict(strict=True, str_strip_whitespace=True, extra="forbid")
    report_id: PositiveId
    prior_id: PositiveId | None
    material: bool
    outcome: Literal["assessed", "conflict", "dismissed_conflict", "unresolved"]
    support_ids: list[PositiveId] = Field(max_length=18)
    basis: str = Field(min_length=2, max_length=500)

    @field_validator("basis")
    @classmethod
    def private_basis(cls, value: str) -> str:
        if privacy_warnings(value):
            raise ValueError("请移除私人联系方式")
        return value


@dataclass
class Assessment:
    experience: Experience
    report_id: int
    payload: dict
    sources: dict[int, SourceRecord]
    versions: dict[int, str]
    origins: dict[int, int]
    confirmed: dict[int, AIClaimScoreReview]


def enabled(exp: Experience) -> bool:
    return settings.ai_review_credibility and ai_review.pilot_enabled() and exp.demo_data


def _assessment(db: Session, exp: Experience) -> tuple[Assessment | None, str]:
    job = db.scalar(select(AIReviewJob).options(joinedload(AIReviewJob.report)).where(
        AIReviewJob.experience_id == exp.id, AIReviewJob.policy_version == ai_review.MIXED_POLICY,
    ).order_by(AIReviewJob.id.desc()).limit(1))
    if job is None:
        return None, "unavailable"
    if (not ai_review._matches_submission(job, exp)
            or exp.status in {"draft", "withdrawn", "returned", "rejected"}):
        return None, "stale"
    report = job.report
    if job.state != "completed" or report is None:
        return None, "unavailable"
    current = ai_review._current_sources(db, exp, report.snapshot, job.policy_version)
    if len(current) != len(report.snapshot):
        return None, "stale"
    payload = report.claim_payload or {}
    if (payload.get("schema_version") != 2 or payload.get("verification", {}).get("state") != "completed"
            or not payload.get("coverage", {}).get("complete") or not payload.get("quality")):
        return None, "unavailable"
    auto_experiences = set(db.scalars(select(AIPublication.experience_id).where(
        AIPublication.experience_id.in_([source.experience_id for source in current.values()
                                        if source.experience_id is not None]),
    )))
    eligible = {key: source for key, source in current.items() if (
        source.experience_id not in auto_experiences
        and (source.experience is None or source.experience.submitter_id != exp.submitter_id)
        and not source.major_course_change and score_eligibility_reason(source) is None
    )}
    origins = independent_groups(list(eligible.values()))
    confirmed = {}
    for entry in db.scalars(select(AIClaimScoreReview).where(
        AIClaimScoreReview.report_id == report.id, AIClaimScoreReview.policy_version == POLICY_VERSION,
    ).order_by(AIClaimScoreReview.id.desc())):
        confirmed.setdefault(entry.claim_id, entry)
    return Assessment(exp, report.id, payload, eligible,
                      {row["source_id"]: row["version"] for row in report.snapshot}, origins, confirmed), "ready"


def _options(ctx: Assessment, claim: dict) -> tuple[set[int], set[int], bool]:
    ver = claim["verification"]
    term = canonical_term(ctx.experience.term)
    scope = claim["scope"]
    comparable = term is not None and scope["type"] == "term_specific" and scope["term"] == term
    comparable = comparable and scope["offering"] == "unspecified" and ver["verdict"] != "possible_conflict"
    supports, opposes = set(), set()
    if comparable:
        for row in ver["judgments"]:
            source = ctx.sources.get(row["source_id"])
            if (not source or row["bucket"] != "same_term" or row["offering_restricted"]
                    or canonical_term(source.term) != term or source_scope(source)[1] != "term_specific"):
                continue
            if row["stance"] == "contradicts":
                opposes.add(source.id)
            elif (row["stance"] == "supports" and not source.unresolved_conflict
                  and (source.claim_review or {}).get("origin") == "independent"):
                supports.add(source.id)
    return supports, opposes, comparable


def _quality_blocked(ctx: Assessment) -> bool:
    quality = ctx.payload["quality"]
    return bool(quality["risk"] or quality["reposts"] or any(
        item["risk"] or item["embedded_fact"] for item in quality["checks"].values()
    ))


def _basis(ctx: Assessment, claim: dict, body: ClaimScoreInput) -> dict:
    supports, opposes, comparable = _options(ctx, claim)
    chosen = set(body.support_ids)
    if len(chosen) != len(body.support_ids) or not chosen <= supports:
        raise HTTPException(422, "仅可选择当前已核查的同范围独立来源")
    if body.outcome == "unresolved":
        if chosen:
            raise HTTPException(422, "适用范围待确认时请清空支持来源")
    elif not comparable:
        raise HTTPException(422, "该主张的学期或授课范围待确认")
    elif opposes and body.outcome == "assessed":
        raise HTTPException(422, "请确认冲突或明确记录排除冲突的依据")
    elif not opposes and body.outcome in {"conflict", "dismissed_conflict"}:
        raise HTTPException(422, "当前没有符合条件的同范围相反证据")
    for left, right in ctx.payload["quality"]["shared_origins"]:
        if {left, right} <= chosen and ctx.origins[left] != ctx.origins[right]:
            raise HTTPException(422, "可能同源的资料须先核实，暂只能选其中一项")
    return {
        "material": body.material, "outcome": body.outcome, "basis": body.basis,
        "origin_groups": sorted({ctx.origins[key] for key in chosen}),
        "official_fact": any(reviewed_official_fact(ctx.sources[key]) for key in chosen),
        "support_ids": sorted(chosen), "opposition_ids": sorted(opposes),
        "evidence_versions": {str(key): ctx.versions[key] for key in sorted(chosen | opposes)},
        "span": claim["span"], "scope": claim["scope"],
    }


def confirm(db: Session, exp: Experience, user: User, claim_id: int, body: ClaimScoreInput) -> dict:
    lock_catalog(db)
    db.refresh(exp)
    ctx, _ = _assessment(db, exp)
    if ctx is None or ctx.report_id != body.report_id or _quality_blocked(ctx):
        raise HTTPException(409, "核查结果已变更或仍待人工处理，请刷新")
    prior = ctx.confirmed.get(claim_id)
    if (prior.id if prior else None) != body.prior_id:
        raise HTTPException(409, "该主张已有新的确认，刷新后重试")
    claim = next((row for row in ctx.payload["claims"] if row["id"] == claim_id and row["kind"] == "fact"), None)
    if claim is None:
        raise HTTPException(422, "仅事实主张需要确认一致性")
    entry = AIClaimScoreReview(report_id=ctx.report_id, claim_id=claim_id, reviewer_id=user.id,
                               policy_version=POLICY_VERSION, inputs=_basis(ctx, claim, body))
    db.add(entry)
    db.flush()
    db.add(OperationLog(actor_id=user.id, action="ai_credibility.confirm", target_type="experience",
                        target_id=str(exp.id), details={"review_id": entry.id, "report_id": ctx.report_id,
                                                        "claim_id": claim_id}))
    ctx.confirmed[claim_id] = entry
    return _view(db, ctx)


def read(db: Session, exp: Experience) -> dict:
    ctx, state = _assessment(db, exp)
    return _view(db, ctx) if ctx else {"state": state}


def _view(db: Session, ctx: Assessment) -> dict:
    exp, payload = ctx.experience, ctx.payload
    claims, terms, scenarios, steps = [], set(), [], []
    facts = []
    for claim in payload["claims"]:
        quote = exp.raw_text[slice(*claim["span"])]
        item = {"id": claim["id"], "kind": claim["kind"], "quote": quote}
        terms.update(claim["scope"]["reported_terms"])
        if claim["kind"] == "fact":
            entry = ctx.confirmed.get(claim["id"])
            supports, opposes, comparable = _options(ctx, claim)
            item.update(support_ids=sorted(supports), opposition_ids=sorted(opposes), comparable=comparable,
                        confirmation=({"id": entry.id, **entry.inputs} if entry else None),
                        historical_difference=claim["verification"]["historical_difference"])
            facts.append(entry.inputs if entry else None)
        elif claim["kind"] in {"subjective", "advice"}:
            check = payload["quality"]["checks"].get(str(claim["id"]), {})
            if check.get("relevant") and not check.get("risk") and not check.get("embedded_fact"):
                if claim["kind"] == "subjective":
                    scenarios.append(quote)
                elif check.get("actionable"):
                    steps.append(quote)
        claims.append(item)
    state = "awaiting_confirmation"
    score_a = None
    material = [item for item in facts if item and item["material"]]
    if _quality_blocked(ctx) or any(item and item["outcome"] == "unresolved" for item in facts):
        state = "held"
    elif all(item is not None for item in facts):
        if material:
            score_a = min(_agreement_points(len(item["origin_groups"]), item["official_fact"],
                                           item["outcome"] == "conflict") for item in material)
            state = "conflict" if any(item["outcome"] == "conflict" for item in material) else "confirmed"
        else:
            state = "no_material_fact"

    current = None
    total = None
    if exp.source and exp.source.demo_data:
        weights, version = get_score_config(db)
        scored = score_source(db, exp.source, weights, version)
        if scored["score"] is not None:
            current = {key: scored[key] for key in ("score_a", "score_s", "score_t", "score_d", "score", "rule_version")}
            if score_a is not None:
                total = _weighted_total(DEFAULT_WEIGHTS, score_a, current["score_s"], current["score_t"], current["score_d"])
    return {"state": state, "report_id": ctx.report_id, "policy_version": POLICY_VERSION,
            "claims": claims, "quality_blocked": _quality_blocked(ctx), "score_a": score_a, "score": total,
            "current": current, "shared_origins": payload["quality"]["shared_origins"],
            "suggestions": {"locator": bool(exp.source), "authorization_recorded": bool(exp.publication_authorized_at),
                            "term": exp.term, "reported_terms": sorted(terms),
                            "submitted_date": exp.experience_date.isoformat() if exp.experience_date else None,
                            "scenario_quotes": scenarios, "actionable_quotes": steps}}
