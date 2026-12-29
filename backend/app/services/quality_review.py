from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..models import SourceRecord, User, utcnow
from .claim_review import known_term
from .input_policy import privacy_warnings
from .source_policy import ALLOWED_RAG_PERMISSIONS


class QualityReviewInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    attribution_basis: str = Field(default="", max_length=500)
    scenario_basis: str = Field(default="", max_length=500)
    actionable_basis: str = Field(default="", max_length=500)

    @field_validator("attribution_basis", "scenario_basis", "actionable_basis")
    @classmethod
    def validate_basis(cls, value: str) -> str:
        if value and (len(value) < 2 or privacy_warnings(value)):
            raise ValueError("请填写简短的核查依据，并移除私人联系方式")
        return value


def quality_review_record(source: SourceRecord, body: QualityReviewInput, actor: User) -> dict:
    if source.permission not in ALLOWED_RAG_PERMISSIONS or not source.content_excerpt.strip():
        raise HTTPException(422, "仅可核查当前获准使用的正文或摘要")
    if body.attribution_basis:
        if source.experience_id is not None:
            raise HTTPException(422, "站内经验通过可追溯的投稿账号认定署名来源")
        if not (source.author.strip() or source.organization.strip()):
            raise HTTPException(422, "请先登记可核查的作者或机构")
    return body.model_dump() | {"reviewed_by": actor.id, "reviewed_at": utcnow().isoformat()}


def _component(maximum: int, awarded: bool, reason: str) -> dict:
    return {"points": maximum if awarded else 0, "maximum": maximum, "reason": reason}


def traceability_components(source: SourceRecord) -> dict:
    review = source.quality_review or {}
    if source.experience_id is not None:
        has_locator = source.experience is not None and source.id is not None
        has_attribution = has_locator and source.experience.submitter is not None
        locator_reason = "internal_record" if has_locator else "record_missing"
        attribution_reason = "internal_account" if has_attribution else "attribution_missing"
    else:
        fixture_locator = source.demo_data and source.link_status == "demo_placeholder" and review.get("reference_locator")
        has_locator = source.link_status == "verified" or bool(fixture_locator)
        locator_reason = "demo_locator" if fixture_locator else "verified_link" if has_locator else "link_pending"
        has_attribution = bool(review.get("attribution_basis") and (source.author.strip() or source.organization.strip()))
        attribution_reason = "attribution_verified" if has_attribution else "attribution_pending"

    known_type = source.source_type in {"student_experience", "external_answer", "official_document", "other"}
    permission = source.permission in ALLOWED_RAG_PERMISSIONS
    return {
        "locator": _component(40, has_locator, locator_reason),
        "attribution": _component(20, has_attribution, attribution_reason),
        "source_type": _component(20, known_type, "type_known" if known_type else "type_unknown"),
        "permission": _component(20, permission, "content_permitted" if permission else "permission_missing"),
    }


def completeness_components(source: SourceRecord, occurrence_known: bool) -> dict:
    review = source.quality_review or {}
    # Scoring eligibility has already checked that the source has a defined course.
    time_known = known_term(source.term) or occurrence_known
    time_reason = "term_known" if known_term(source.term) else "occurrence_known" if time_known else "time_missing"
    scenario = review.get("scenario_basis")
    actionable = review.get("actionable_basis")
    return {
        "course": _component(20, True, "course_known"),
        "time": _component(20, time_known, time_reason),
        "scenario": _component(30, bool(scenario), "scenario_confirmed" if scenario else
                                "scenario_pending" if scenario is None else "scenario_missing"),
        "actionable": _component(30, bool(actionable), "actionable_confirmed" if actionable else
                                  "actionable_pending" if actionable is None else "actionable_missing"),
    }
