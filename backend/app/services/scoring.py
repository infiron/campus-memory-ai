from datetime import datetime, timezone
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload
from ..models import SourceRecord, SystemSetting
from .claim_review import independent_groups, reviewed_official_fact, score_eligibility_reason, source_scope
from .source_policy import ALLOWED_RAG_PERMISSIONS, public_source_filters

DEFAULT_WEIGHTS = {"A": 0.40, "S": 0.25, "T": 0.20, "D": 0.15}
DEFAULT_RULE_VERSION = "V1.0"


def get_score_config(db: Session, version: str | None = None) -> tuple[dict, str]:
    if version:
        archived = db.scalar(select(SystemSetting).where(SystemSetting.key == f"score_weights_{version}"))
        if archived:
            return archived.value or DEFAULT_WEIGHTS.copy(), archived.version or version
        current = db.scalar(select(SystemSetting).where(SystemSetting.key == "score_weights"))
        if current and current.version == version:
            return current.value or DEFAULT_WEIGHTS.copy(), current.version or version
        return DEFAULT_WEIGHTS.copy(), version
    setting = db.scalar(select(SystemSetting).where(SystemSetting.key == "score_weights"))
    if not setting:
        return DEFAULT_WEIGHTS.copy(), DEFAULT_RULE_VERSION
    return setting.value or DEFAULT_WEIGHTS.copy(), setting.version or DEFAULT_RULE_VERSION


def source_occurrence_date(source: SourceRecord) -> datetime | None:
    if source.experience_id is None or source.experience_date_reviewed:
        return source.experience_date
    # Legacy seed fixtures contain authored synthetic dates. Reviewer-created EXP records
    # used the draft creation time in this field until occurrence dates were introduced.
    code = source.source_code or ""
    if source.demo_data and (code in {"M1", "M4", "DEMO-DS-01", "DEMO-DM-01"} or code.startswith("DEMO-BULK-")):
        return source.experience_date
    return None


def source_date_basis(source: SourceRecord) -> tuple[datetime | None, str]:
    occurrence = source_occurrence_date(source)
    if occurrence is not None:
        return occurrence, "experience_date"
    if source.experience_id is None and source.published_at is not None:
        return source.published_at, "published_at"
    return None, "unknown"


def _full_months_between(earlier: datetime, later: datetime) -> int:
    months = (later.year - earlier.year) * 12 + later.month - earlier.month
    if later.day < earlier.day:
        months -= 1
    return max(months, 0)


def _timeliness(source: SourceRecord, now: datetime) -> tuple[float, dict]:
    source_date, basis = source_date_basis(source)
    months = _full_months_between(source_date, now) if source_date is not None else None
    score = 30.0
    if months is not None and not source.major_course_change:
        if months <= 6:
            score = 100.0
        elif months <= 12:
            score = 80.0
        elif months <= 24:
            score = 60.0
    return score, {
        "basis": basis,
        "date": source_date.date().isoformat() if source_date is not None else None,
        "reference_date": now.date().isoformat(),
        "elapsed_months": months,
        "major_course_change": source.major_course_change,
    }


def _completeness_score(source: SourceRecord) -> float:
    score = 0.0
    # The course field is meaningful only when the source is assigned to a course.
    if source.course_name.strip():
        score += 20
    if source.term.strip():
        score += 20
    if source.has_concrete_scenario:
        score += 30
    if source.has_actionable_detail:
        score += 30
    return score


def _traceability_score(source: SourceRecord) -> float:
    score = 0.0
    # A stable record ID is acceptable for internal experiences; external items need a URL.
    if (source.experience_id is not None and source.id is not None) or source.url.strip():
        score += 40
    if source.author_verified or source.organization.strip():
        score += 20
    if source.source_type.strip():
        score += 20
    if source.permission in ALLOWED_RAG_PERMISSIONS:
        score += 20
    return min(score, 100.0)


def score_source(db: Session, source: SourceRecord, weights: dict | None = None, rule_version: str = DEFAULT_RULE_VERSION, now: datetime | None = None) -> dict:
    weights = weights or DEFAULT_WEIGHTS
    ineligible_reason = score_eligibility_reason(source)
    if ineligible_reason is not None:
        return {
            "source_id": source.id, "source_code": source.source_code, "title": source.title,
            "score_a": None, "score_s": None, "score_t": None, "score_d": None,
            "score": None, "grade": "不计分", "most_credible": False,
            "independent_candidates": 0, "limitations": [ineligible_reason], "rule_version": rule_version,
        }

    now = now or source.score_reference_date or datetime.now(timezone.utc).replace(tzinfo=None)
    if now.tzinfo is not None:
        now = now.astimezone(timezone.utc).replace(tzinfo=None)
    scope = source_scope(source)
    assert scope is not None
    group = []
    if source.course_id is not None:
        group_stmt = select(SourceRecord).where(
            SourceRecord.school == source.school,
            SourceRecord.course_id == source.course_id,
            or_(SourceRecord.claim_review["key"].as_string() == scope[0],
                func.lower(SourceRecord.claim_group) == scope[0],
                SourceRecord.claim_group == source.claim_group),
            *public_source_filters(include_link_only=False),
        ).options(joinedload(SourceRecord.experience), joinedload(SourceRecord.course))
        group = [row for row in db.scalars(group_stmt)
                 if source_scope(row) == scope and score_eligibility_reason(row) is None]

    ranked_origins = independent_groups([row for row in group
                                         if (row.claim_review or {}).get("origin") == "independent"])
    assessed_origin = (source.claim_review or {}).get("origin", "unverified")
    own_origin = ranked_origins.get(source.id)
    n = len(set(ranked_origins.values())) if own_origin is not None else 0
    merged_origin = own_origin is not None and sum(key == own_origin for key in ranked_origins.values()) > 1
    group_conflict = source.unresolved_conflict or any(item.unresolved_conflict for item in group)
    agreement = 100.0 if n >= 3 else 80.0 if n == 2 else 50.0
    official_fact = reviewed_official_fact(source)
    a = 20.0 if group_conflict else 80.0 if official_fact else agreement
    s = _traceability_score(source)
    t, timeliness = _timeliness(source, now)
    d = _completeness_score(source)
    total = round(weights["A"] * a + weights["S"] * s + weights["T"] * t + weights["D"] * d, 1)

    limitations: list[str] = []
    if assessed_origin == "unverified":
        limitations.append("独立性未核实，仅计单条来源，不为其他来源增加佐证")
    elif assessed_origin == "shared":
        limitations.append("已标为同源，不为其他来源增加独立佐证")
    if merged_origin:
        limitations.append("与相同出处或内容的资料合并计为一个来源")
    if n <= 1:
        limitations.append("独立来源单一，样本有限")
    if not source.term:
        limitations.append("未注明经历学期或适用时间")
    if not source.author_verified and not source.organization:
        limitations.append("作者或机构缺少可核验信息")
    if source.unresolved_conflict:
        limitations.append("存在未解决的实质性冲突")
    if total >= 80 and (n >= 2 or official_fact) and not group_conflict:
        grade = "较高"
    elif total >= 60:
        grade = "中等"
    else:
        grade = "较低"
    # A single subjective student experience cannot be rated above medium, regardless of total.
    if source.source_type == "student_experience" and n <= 1 and not official_fact and grade == "较高":
        grade = "中等"

    top_candidates = {}
    if n >= 2 and not group_conflict:
        for item in group:
            if item.id not in ranked_origins:
                continue
            item_s = _traceability_score(item)
            item_t, _ = _timeliness(item, item.score_reference_date or now)
            item_d = _completeness_score(item)
            item_a = 80.0 if reviewed_official_fact(item) else agreement
            item_total = round(weights["A"] * item_a + weights["S"] * item_s
                               + weights["T"] * item_t + weights["D"] * item_d, 1)
            rank = (item_total, source_date_basis(item)[0] or datetime.min, item_s)
            origin = ranked_origins[item.id]
            candidate = (rank, -item.id)
            if candidate > top_candidates.get(origin, ((-1, datetime.min, -1), 0)):
                top_candidates[origin] = candidate
    top_rank = max((rank for rank, _ in top_candidates.values()), default=None)
    most_credible = bool(top_rank and top_rank[0] >= 60 and timeliness["date"]
                         and top_candidates.get(own_origin) == (top_rank, -source.id))
    tied_for_first = most_credible and sum(rank == top_rank for rank, _ in top_candidates.values()) > 1
    independent_candidates = n
    if group_conflict:
        limitations.append("同一范围存在未解决冲突，取消最可信标签")
    if independent_candidates < 2:
        limitations.append("至少需要两个独立候选才能标注最可信参考")
    return {
        "source_id": source.id, "source_code": source.source_code, "title": source.title,
        "school": source.school, "course_name": source.course_name, "term": source.term, "claim_group": source.claim_group, "source_type": source.source_type,
        "permission": source.permission, "status": source.status, "duplicate_of_id": source.duplicate_of_id,
        "score_a": a, "score_s": s, "score_t": t, "score_d": d,
        "score": total, "grade": grade, "most_credible": most_credible, "tied_for_first": tied_for_first,
        "independent_candidates": independent_candidates, "limitations": limitations,
        "agreement": {
            "claim": source.claim_group, "scope": scope[1], "term": source.term if scope[2] else None,
            "verified_origins": n, "origin_status": assessed_origin, "merged_origin": merged_origin,
            "unresolved_conflict": bool(group_conflict), "official_fact": official_fact,
        },
        "rule_version": rule_version, "score_reference_date": timeliness["reference_date"], "timeliness": timeliness,
        "content_excerpt": source.content_excerpt, "url": source.url,
        "demo_data": source.demo_data,
    }


def score_sources(db: Session, sources: list[SourceRecord]) -> list[dict]:
    weights, version = get_score_config(db)
    scored = [score_source(db, source, weights, version) for source in sources]
    # Sort by score while leaving unscored reposts after scored records.
    scored.sort(key=lambda item: (item["score"] is None, -(item["score"] or 0), item.get("source_code") or ""))
    return scored
