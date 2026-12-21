from dataclasses import dataclass, field
from datetime import date, datetime, timezone
import math
import re
from collections import Counter, defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from ..models import Experience, SourceRecord, SystemSetting
from .claim_review import independent_groups, reviewed_official_fact, score_eligibility_reason, source_scope
from .quality_review import completeness_components, traceability_components
from .source_policy import public_source_filters

DEFAULT_WEIGHTS = {"A": 0.40, "S": 0.25, "T": 0.20, "D": 0.15}
DEFAULT_RULE_VERSION = "V1.0"


WEIGHT_SUM_TOLERANCE = 0.0001
RULE_VERSION_PATTERN = r"^V[1-9][0-9]*\.0$"
ACTIVE_SCORE_KEY = "score_weights"
ARCHIVE_SCORE_PREFIX = "score_weights_"


class ScoreRuleError(ValueError):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


def valid_score_weights(weights: dict) -> bool:
    if not isinstance(weights, dict) or weights.keys() != DEFAULT_WEIGHTS.keys():
        return False
    if not all(type(value) in (int, float) and 0 <= value <= 1 and math.isfinite(value)
               for value in weights.values()):
        return False
    # Compare to the endpoints so exactly 0.9999 and 1.0001 are accepted.
    return 1 - WEIGHT_SUM_TOLERANCE <= math.fsum(weights.values()) <= 1 + WEIGHT_SUM_TOLERANCE


def score_formula(weights: dict) -> str:
    return "C = " + " + ".join(f"{weights[key]:.12g} × {key}" for key in DEFAULT_WEIGHTS)


def get_score_config(db: Session, version: str | None = None) -> tuple[dict, str]:
    setting = db.scalar(select(SystemSetting).where(SystemSetting.key == ACTIVE_SCORE_KEY))
    if version is not None and (setting is None or setting.version != version):
        setting = db.scalar(select(SystemSetting).where(SystemSetting.key == f"{ARCHIVE_SCORE_PREFIX}{version}"))
    if setting is None:
        if version in (None, DEFAULT_RULE_VERSION):
            return DEFAULT_WEIGHTS.copy(), DEFAULT_RULE_VERSION
        raise ScoreRuleError(404, "未找到指定的评分规则版本。")
    if (not setting.version or not re.fullmatch(RULE_VERSION_PATTERN, setting.version)
            or (version is not None and setting.version != version) or not valid_score_weights(setting.value)):
        raise ScoreRuleError(503, "评分规则配置无效，请联系管理员。")
    return dict(setting.value), setting.version


@dataclass
class ScoredGroup:
    rows: list[dict]
    origins: dict[int, int]
    conflict: bool


@dataclass
class ScoreRun:
    weights: dict
    version: str
    now: datetime
    groups: dict[tuple, ScoredGroup] = field(default_factory=dict)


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


def _full_months_between(earlier: date, later: date) -> int:
    months = (later.year - earlier.year) * 12 + later.month - earlier.month
    if later.day < earlier.day:
        months -= 1
    return max(months, 0)


def _timeliness_points(months: int | None, major_course_change: bool) -> float:
    if months is None or major_course_change or months > 24:
        return 30.0
    if months <= 6:
        return 100.0
    return 80.0 if months <= 12 else 60.0


def _timeliness(source: SourceRecord, now: datetime) -> tuple[float, dict]:
    source_date, basis = source_date_basis(source)
    months = _full_months_between(source_date, now) if source_date is not None else None
    return _timeliness_points(months, source.major_course_change), {
        "basis": basis,
        "date": source_date.date().isoformat() if source_date is not None else None,
        "reference_date": now.date().isoformat(),
        "elapsed_months": months,
        "major_course_change": source.major_course_change,
    }


def _quality_components(source: SourceRecord) -> dict:
    return {
        "traceability": traceability_components(source),
        "completeness": completeness_components(source, source_occurrence_date(source) is not None),
    }


def _unscored(source: SourceRecord, reason: str, rule_version: str) -> dict:
    return {
        "source_id": source.id, "source_code": source.source_code, "title": source.title,
        "score_a": None, "score_s": None, "score_t": None, "score_d": None,
        "score": None, "grade": "不计分", "most_credible": False, "tied_for_first": False,
        "independent_candidates": 0, "limitations": [reason], "rule_version": rule_version,
    }


def _group_key(source: SourceRecord) -> tuple:
    if source.course_id is None:
        return ("source", source.id)
    return ("claim", source.school, source.course_id, *source_scope(source))


def _agreement_points(independent_count: int, official_fact: bool, conflict: bool) -> float:
    if conflict:
        return 20.0
    if official_fact or independent_count == 2:
        return 80.0
    return 100.0 if independent_count >= 3 else 50.0


def _weighted_total(weights: dict, a: float, s: float, t: float, d: float) -> float:
    return round(weights["A"] * a + weights["S"] * s + weights["T"] * t + weights["D"] * d, 1)


def _credibility_grade(total: float, independent_count: int, official_fact: bool, conflict: bool) -> str:
    if total >= 80 and (independent_count >= 2 or official_fact) and not conflict:
        return "较高"
    return "中等" if total >= 60 else "较低"


def _score_row(
    source: SourceRecord, weights: dict, rule_version: str, now: datetime,
    independent_count: int, merged_origin: bool, group_conflict: bool,
) -> dict:
    official_fact = reviewed_official_fact(source)
    a = _agreement_points(independent_count, official_fact, group_conflict)
    quality = _quality_components(source)
    s = sum(item["points"] for item in quality["traceability"].values())
    t, timeliness = _timeliness(source, source.score_reference_date or now)
    d = sum(item["points"] for item in quality["completeness"].values())
    total = _weighted_total(weights, a, s, t, d)

    assessed_origin = (source.claim_review or {}).get("origin", "unverified")
    limitations = []
    if assessed_origin == "unverified":
        limitations.append("独立性未核实，仅计单条来源，不为其他来源增加佐证")
    elif assessed_origin == "shared":
        limitations.append("已标为同源，不为其他来源增加独立佐证")
    if merged_origin:
        limitations.append("与相同出处或内容的资料合并计为一个来源")
    if independent_count <= 1:
        limitations.append("独立来源单一，样本有限")
    if not quality["completeness"]["time"]["points"]:
        limitations.append("未注明经历学期或适用时间")
    if not quality["traceability"]["attribution"]["points"]:
        limitations.append("作者或机构缺少可核验信息")
    if source.unresolved_conflict:
        limitations.append("存在未解决的实质性冲突")
    if group_conflict:
        limitations.append("同一范围存在未解决冲突，取消最可信标签")
    if independent_count < 2:
        limitations.append("至少需要两个独立候选才能标注最可信参考")

    grade = _credibility_grade(total, independent_count, official_fact, group_conflict)

    _, scope, term = source_scope(source)
    return {
        "source_id": source.id, "source_code": source.source_code, "title": source.title,
        "school": source.school, "course_name": source.course_name, "term": source.term,
        "claim_group": source.claim_group, "source_type": source.source_type,
        "permission": source.permission, "status": source.status, "duplicate_of_id": source.duplicate_of_id,
        "score_a": a, "score_s": s, "score_t": t, "score_d": d, "score": total, "grade": grade,
        "independent_candidates": independent_count, "limitations": limitations,
        "agreement": {
            "claim": source.claim_group, "scope": scope, "term": source.term if term else None,
            "verified_origins": independent_count, "origin_status": assessed_origin, "merged_origin": merged_origin,
            "unresolved_conflict": bool(group_conflict), "official_fact": official_fact,
        },
        "rule_version": rule_version, "score_reference_date": timeliness["reference_date"], "timeliness": timeliness,
        "quality_breakdown": quality, "content_excerpt": source.content_excerpt, "url": source.url,
        "demo_data": source.demo_data,
    }


def _rank_key(row: dict) -> tuple:
    return row["score"], row["independent_candidates"], row["timeliness"]["date"] or "", row["score_s"]


def _badge_blocker(row: dict, origins: dict[int, int]) -> str | None:
    traceability = row["quality_breakdown"]["traceability"]
    if row["source_id"] not in origins:
        return "origin_unverified"
    if row.get("agreement", {}).get("ai_assessment") == "current" and row["independent_candidates"] < 2:
        return "too_few_origins"
    if not traceability["locator"]["points"]:
        return "locator_unverified"
    if not row["timeliness"]["date"]:
        return "date_missing"
    if not traceability["source_type"]["points"]:
        return "source_type_unknown"
    return None


def _score_group(db: Session | None, sources: list[SourceRecord], weights: dict, rule_version: str, now: datetime) -> ScoredGroup:
    from .ai_credibility import resolve_public

    origins = independent_groups([source for source in sources if
                                  (source.claim_review or {}).get("origin") == "independent"])
    origin_sizes = Counter(origins.values())
    conflict = any(source.unresolved_conflict for source in sources)
    rows = []
    for source in sources:
        origin = origins.get(source.id)
        rows.append(_score_row(source, weights, rule_version, now, len(origin_sizes) if origin is not None else 0,
                               origin_sizes[origin] > 1, conflict))

    badge_conflict = conflict
    for row, source in zip(rows, sources):
        resolved = resolve_public(db, source, rule_version) if db is not None else None
        if resolved is None:
            continue
        row["agreement"]["ai_assessment"] = resolved["state"]
        row["agreement"]["ai_conflict_resolved"] = resolved.get("conflict_resolved", False)
        row_conflict = conflict or resolved["unresolved_conflict"]
        badge_conflict |= row_conflict
        row["agreement"]["unresolved_conflict"] = row_conflict
        a = resolved["score_a"]
        if a is not None:
            row["independent_candidates"] = resolved["independent_candidates"]
            row["agreement"]["verified_origins"] = resolved["independent_candidates"]
            row["agreement"]["official_fact"] = resolved["official_fact"]
            if not conflict:
                row["score_a"] = a
                row["score"] = _weighted_total(weights, a, row["score_s"], row["score_t"], row["score_d"])
        row["grade"] = _credibility_grade(row["score"], row["independent_candidates"],
                                          row["agreement"]["official_fact"], row_conflict)
    _rank_rows(rows, origins, badge_conflict, _group_key(sources[0]))
    return ScoredGroup(rows, origins, badge_conflict)


def _rank_rows(rows: list[dict], origins: dict[int, int], conflict: bool, group_key: tuple | None) -> None:
    # The record ID orders exact ties without breaking their shared position.
    rows.sort(key=lambda row: row["source_id"])
    rows.sort(key=_rank_key, reverse=True)
    lead_key = _rank_key(rows[0])
    insufficient = lead_key[0] < 60
    group_blocker = None
    if conflict:
        group_blocker = "conflict"
    elif insufficient:
        group_blocker = "insufficient_score"
    elif len(set(origins.values())) < 2:
        group_blocker = "too_few_origins"

    badge_by_origin = {}
    if group_blocker is None:
        for row in rows:
            if _rank_key(row) != lead_key:
                break
            source_id = row["source_id"]
            if _badge_blocker(row, origins) is None:
                badge_by_origin.setdefault(origins[source_id], source_id)

    winners = set(badge_by_origin.values())
    counts = Counter(_rank_key(row) for row in rows)
    previous_key = None
    for index, row in enumerate(rows, start=1):
        key = _rank_key(row)
        if key != previous_key:
            position = index
            previous_key = key
        awarded = row["source_id"] in winners
        reason = group_blocker
        if reason is None and not awarded:
            if position == 1:
                reason = _badge_blocker(row, origins) or "origin_already_represented"
            elif not winners:
                reason = "leader_missing_evidence"
        row.update(most_credible=awarded, tied_for_first=awarded and len(winners) > 1, ranking={
            "group": group_key, "position": position, "tied": counts[key] > 1,
            "badge_reason": reason, "insufficient": insufficient,
        })


def score_source(
    db: Session, source: SourceRecord, weights: dict | None = None,
    rule_version: str = DEFAULT_RULE_VERSION, now: datetime | None = None,
    *, groups: dict[tuple, ScoredGroup] | None = None,
) -> dict:
    reason = score_eligibility_reason(source)
    if reason is not None:
        return _unscored(source, reason, rule_version)
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is not None:
        now = now.astimezone(timezone.utc).replace(tzinfo=None)
    group_key = _group_key(source)
    cached = groups.get(group_key) if groups is not None else None
    if cached is not None:
        row = next((row for row in cached.rows if row["source_id"] == source.id), None)
        return row if row is not None else _unscored(source, "source_unavailable", rule_version)
    sources = [source]
    if source.course_id is not None:
        scope = source_scope(source)
        statement = select(SourceRecord).where(
            SourceRecord.school == source.school, SourceRecord.course_id == source.course_id,
            SourceRecord.id != source.id, *public_source_filters(include_link_only=False),
        ).options(joinedload(SourceRecord.experience).joinedload(Experience.submitter))
        sources.extend(row for row in db.scalars(statement)
                       if source_scope(row) == scope and score_eligibility_reason(row) is None)

    group = _score_group(db, sources, weights or DEFAULT_WEIGHTS, rule_version, now)
    if groups is not None:
        groups[group_key] = group
    return next(row for row in group.rows if row["source_id"] == source.id)


def score_sources(sources: list[SourceRecord], weights: dict, rule_version: str,
                  *, db: Session | None = None) -> list[dict]:
    groups = defaultdict(list)
    unscored = []
    for source in sources:
        reason = score_eligibility_reason(source)
        if reason is None:
            groups[_group_key(source)].append(source)
        else:
            unscored.append(_unscored(source, reason, rule_version))

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    result = []
    for key in sorted(groups):
        result.extend(_score_group(db, groups[key], weights, rule_version, now).rows)
    return result + sorted(unscored, key=lambda row: row["source_code"] or "")
