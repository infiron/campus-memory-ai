from typing import Literal
from unicodedata import normalize
from urllib.parse import urlsplit

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from ..models import Course, Experience, SourceRecord, User, utcnow
from .input_policy import privacy_warnings
from .source_policy import can_use_as_evidence, public_source_filters


ClaimScope = Literal["term_specific", "general_advice"]
OriginAssessment = Literal["unverified", "independent", "shared"]
UNSPECIFIED = {"", "未知", "不详", "未注明", "未指定", "unknown", "n/a"}
UNSPECIFIED_TERMS = UNSPECIFIED | {"未注明学期", "学期未知", "不限", "全部学期", "所有学期"}


class ClaimReviewInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    scope: ClaimScope
    origin: OriginAssessment
    original_source_id: int | None = Field(default=None, ge=1, le=2**63 - 1)
    basis: str = Field(default="", max_length=1000)


class ClaimReviewUpdate(ClaimReviewInput):
    claim_group: str = Field(min_length=2, max_length=180)
    expected_updated_at: str = Field(max_length=32)
    unresolved_conflict: StrictBool | None = None


class ClaimMatches(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    experience_id: int | None = Field(default=None, ge=1, le=2**63 - 1)
    source_id: int | None = Field(default=None, ge=1, le=2**63 - 1)
    course_id: int | None = Field(default=None, ge=1, le=2**63 - 1)
    term: str = Field(default="", max_length=80)
    claim_group: str = Field(default="", max_length=180)
    scope: ClaimScope = "term_specific"
    url: str = Field(default="", max_length=2000)


def comparison_text(value: str) -> str:
    return " ".join(normalize("NFKC", value or "").casefold().split())


def known_term(term: str) -> bool:
    return comparison_text(term) not in UNSPECIFIED_TERMS


def scope_key(claim: str, term: str, scope: ClaimScope) -> tuple[str, str, str] | None:
    claim = comparison_text(claim)
    if claim in UNSPECIFIED or claim == "general_course_experience":
        return None
    if scope == "general_advice":
        return claim, scope, ""
    return (claim, scope, comparison_text(term)) if known_term(term) else None


def source_scope(source: SourceRecord) -> tuple[str, str, str] | None:
    assessment = source.claim_review or {}
    return scope_key(source.claim_group, source.term, assessment.get("scope", "term_specific"))


def url_origin(url: str) -> tuple | None:
    if not url or any(char.isspace() or ord(char) < 32 or char in r"\<>" for char in url):
        return None
    try:
        parts = urlsplit(url)
        if (parts.scheme not in {"http", "https"} or not parts.hostname
                or parts.username is not None or parts.password is not None):
            return None
        port = parts.port
        if port == 0:
            return None
    except ValueError:
        return None
    if (parts.scheme, port) in {("http", 80), ("https", 443)}:
        port = None
    # Keep query and fragment because either can identify different works on the same site.
    return parts.hostname.casefold(), port, parts.path or "/", parts.query, parts.fragment


def score_eligibility_reason(source: SourceRecord) -> str | None:
    if not can_use_as_evidence(source):
        return "转载已归并，不重复评分" if source.duplicate_of_id else "来源状态或使用权限不允许评分"
    if source.experience_id is None and url_origin(source.url) is None:
        return "缺少可定位的原始链接或站内记录"
    if source.course_id is not None and (
        not source.course or not source.course.active or source.school != source.course.school
    ):
        return "课程已停用或来源学校与课程范围不一致"
    if (comparison_text(source.school) in UNSPECIFIED or comparison_text(source.course_name) in UNSPECIFIED
            or source_scope(source) is None):
        return "须明确学校、课程、具体主张及适用学期，或核实为一般建议"
    return None


def reviewed_official_fact(source: SourceRecord) -> bool:
    review = source.claim_review or {}
    return bool(source.source_type == "official_document" and source.official and source.current_official_fact
                and source.link_status == "verified" and review.get("scope") == "term_specific"
                and review.get("origin") == "independent")


def claim_review_record(
    db: Session, source: SourceRecord, claim_group: str, body: ClaimReviewInput, actor: User,
) -> dict:
    if source.course_id is None:
        raise HTTPException(422, "请为主张核查关联一门已启用的目录课程")
    if scope_key(claim_group, source.term, body.scope) is None:
        raise HTTPException(422, "请填写具体主张和适用学期，或选择经核查的一般建议")
    if body.scope == "general_advice" and source.current_official_fact:
        raise HTTPException(422, "适用某学期的正式事实不能归入跨学期一般建议")
    if body.scope == "general_advice" or body.origin != "unverified":
        if len(body.basis) < 2:
            raise HTTPException(422, "请填写核查依据，说明独立出处、同源关系或跨学期适用性")
    if privacy_warnings(body.basis) or privacy_warnings(claim_group):
        raise HTTPException(422, "请移除主张或核查依据中的私人联系方式")
    if body.origin == "shared":
        original = db.get(SourceRecord, body.original_source_id) if body.original_source_id else None
        if (not original or original.id == source.id or original.course_id != source.course_id
                or original.school != source.school or score_eligibility_reason(original) is not None
                or source_scope(original) != scope_key(claim_group, source.term, body.scope)
                or (original.claim_review or {}).get("origin") != "independent"):
            raise HTTPException(422, "请选择同一主张范围内、当前有效且已核查独立的原始来源")
    elif body.original_source_id is not None:
        raise HTTPException(422, "只有标为同源时才能选填原始来源")
    return {
        "scope": body.scope, "key": comparison_text(claim_group), "origin": body.origin,
        "original_source_id": body.original_source_id, "basis": body.basis,
        "reviewed_by": actor.id, "reviewed_at": utcnow().isoformat(),
    }


def review_suggestions(
    db: Session, course: Course, body: ClaimMatches,
    experience: Experience | None = None, source: SourceRecord | None = None,
) -> list[dict]:
    term = experience.term if experience else source.term if source else body.term
    selected_scope = scope_key(body.claim_group, term, body.scope)
    if selected_scope is None:
        raise HTTPException(422, "请先填写具体主张与适用学期，或选择一般建议")
    owner = experience.submitter_id if experience else source.experience.submitter_id if source and source.experience else None
    original = url_origin(source.url if source else body.url)
    excerpt = comparison_text(experience.raw_text if experience else source.content_excerpt if source else "")
    query = select(SourceRecord).where(
        SourceRecord.course_id == course.id, SourceRecord.school == course.school,
        *public_source_filters(include_link_only=False),
    ).options(joinedload(SourceRecord.experience), joinedload(SourceRecord.course)).order_by(SourceRecord.id)
    matches = []
    for row in db.scalars(query):
        if (source and row.id == source.id) or (experience and row.experience_id == experience.id):
            continue
        same_scope = source_scope(row) == selected_scope
        same_origin = bool(
            (owner is not None and row.experience and row.experience.submitter_id == owner)
            or (original and url_origin(row.url) == original)
            or (excerpt and comparison_text(row.content_excerpt) == excerpt)
        )
        if same_scope or same_origin:
            matches.append({
                "id": row.id, "source_code": row.source_code, "title": row.title,
                "term": row.term, "same_scope": same_scope, "possible_same_origin": same_origin,
                "can_link": bool(same_scope and score_eligibility_reason(row) is None
                                 and (row.claim_review or {}).get("origin") == "independent"),
            })
    matches.sort(key=lambda item: (not item["possible_same_origin"], not item["same_scope"], item["id"]))
    return matches[:12]


def independent_groups(sources: list[SourceRecord]) -> dict[int, int]:
    parents = {source.id: source.id for source in sources}
    seen = {}

    def root(item_id):
        while parents[item_id] != item_id:
            parents[item_id] = parents[parents[item_id]]
            item_id = parents[item_id]
        return item_id

    for source in sources:
        identity = ("contributor", source.experience.submitter_id) if source.experience else ("url", url_origin(source.url))
        for key in (identity, ("excerpt", comparison_text(source.content_excerpt))):
            previous = seen.setdefault(key, source.id)
            parents[root(source.id)] = root(previous)
    return {source_id: root(source_id) for source_id in parents}
