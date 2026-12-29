from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictBool
from sqlalchemy.orm import Session

from ..models import EvidenceLink
from .scoring import (
    ScoreRun, _agreement_points, _credibility_grade, _full_months_between, _rank_rows,
    _timeliness_points, _weighted_total, get_score_config, valid_score_weights,
)

CALCULATION_VERSION = 1
Points = Annotated[int, Field(strict=True, ge=0, le=100)]
Index = Annotated[int, Field(strict=True, ge=0)]


class ComparisonInput(BaseModel):
    origin: Index | None
    s: Points
    d: Points
    date: date | None
    reference_date: date
    major_course_change: StrictBool
    official_fact: StrictBool
    verified_locator: StrictBool
    recognized_type: StrictBool


class ResolvedComparisonInput(ComparisonInput):
    agreement_band: Literal[20, 50, 80, 100]
    unresolved_conflict: StrictBool
    independent_candidates: Index
    ai_current: StrictBool


class ComparisonGroup(BaseModel):
    conflict: StrictBool
    rows: list[ComparisonInput] = Field(min_length=1)


class CitationPosition(BaseModel):
    group: Index
    row: Index
    ranking: dict
    most_credible: StrictBool
    tied_for_first: StrictBool


class ReplaySnapshot(BaseModel):
    calculation_version: Literal[1]
    rule_version: str
    weights: dict
    answer_conflict: StrictBool
    groups: list[ComparisonGroup]
    citations: dict[str, CitationPosition]


class ResolvedComparisonGroup(ComparisonGroup):
    rows: list[ResolvedComparisonInput] = Field(min_length=1)


class ResolvedReplaySnapshot(ReplaySnapshot):
    calculation_version: Literal[2]
    groups: list[ResolvedComparisonGroup]


def citation_rank(row: dict, answer_conflict: bool) -> dict:
    ranking = row.get("ranking")
    badge = bool(row.get("most_credible"))
    supplement = row.get("citation_use") == "supplement"
    if ranking is not None and badge and (answer_conflict or supplement):
        ranking = ranking | {"badge_reason": "answer_conflict" if answer_conflict else "supplement_only"}
    awarded = badge and not (answer_conflict or supplement)
    return {"ranking": ranking, "most_credible": awarded, "tied_for_first": awarded and bool(row.get("tied_for_first"))}


def _saved_rank(row: dict, answer_conflict: bool) -> dict:
    result = citation_rank(row, answer_conflict)
    result["ranking"] = {key: value for key, value in result["ranking"].items() if key != "group"}
    return result


def capture_score_replay(run: ScoreRun, citations: list[dict], answer_conflict: bool) -> dict | None:
    cited = {item["id"]: item for item in citations if item["score"] is not None}
    if not cited:
        return None
    groups = []
    positions = {}
    resolved = False
    for group in run.groups.values():
        if not any(row["source_id"] in cited for row in group.rows):
            continue
        # Local ordinals preserve the tie display order without retaining the original peer IDs.
        local_origins = {}
        inputs = []
        for index, row in enumerate(sorted(group.rows, key=lambda item: item["source_id"])):
            source_id = row["source_id"]
            origin = group.origins.get(source_id)
            local_origin = local_origins.setdefault(origin, len(local_origins)) if origin is not None else None
            timeliness = row["timeliness"]
            traceability = row["quality_breakdown"]["traceability"]
            resolved |= "ai_assessment" in row["agreement"]
            inputs.append({
                "agreement_band": int(row["score_a"]),
                "unresolved_conflict": row["agreement"]["unresolved_conflict"],
                "independent_candidates": row["independent_candidates"],
                "ai_current": row["agreement"].get("ai_assessment") == "current",
                "origin": local_origin, "s": row["score_s"], "d": row["score_d"],
                "date": timeliness["date"], "reference_date": timeliness["reference_date"],
                "major_course_change": timeliness["major_course_change"],
                "official_fact": row["agreement"]["official_fact"],
                "verified_locator": bool(traceability["locator"]["points"]),
                "recognized_type": bool(traceability["source_type"]["points"]),
            })
            if source_id in cited:
                shown_row = row | {"citation_use": cited[source_id].get("citation_use")}
                positions[str(source_id)] = {"group": len(groups), "row": index, **_saved_rank(shown_row, answer_conflict)}
        groups.append({"conflict": group.conflict, "rows": inputs})
    if not resolved:
        for group in groups:
            for row in group["rows"]:
                del row["agreement_band"], row["unresolved_conflict"], row["independent_candidates"], row["ai_current"]
    return {"calculation_version": 2 if resolved else CALCULATION_VERSION, "rule_version": run.version, "weights": run.weights,
            "answer_conflict": answer_conflict, "groups": groups, "citations": positions}


def _replay_group(group: ComparisonGroup, weights: dict) -> dict[int, dict]:
    origins = {index: row.origin for index, row in enumerate(group.rows) if row.origin is not None}
    origin_count = len(set(origins.values()))
    rows = []
    for index, row in enumerate(group.rows):
        independent_count = origin_count if index in origins else 0
        conflict = group.conflict
        a = _agreement_points(independent_count, row.official_fact, conflict)
        ai_current = False
        if isinstance(row, ResolvedComparisonInput):
            a, conflict = row.agreement_band, row.unresolved_conflict
            independent_count, ai_current = row.independent_candidates, row.ai_current
        months = _full_months_between(row.date, row.reference_date) if row.date is not None else None
        t = _timeliness_points(months, row.major_course_change)
        total = _weighted_total(weights, a, row.s, t, row.d)
        rows.append({
            "source_id": index, "independent_candidates": independent_count,
            "agreement": {"ai_assessment": "current" if ai_current else None},
            "score_a": a, "score_s": row.s, "score_t": t, "score_d": row.d, "score": total,
            "grade": _credibility_grade(total, independent_count, row.official_fact, conflict),
            "timeliness": {"date": row.date.isoformat() if row.date else None},
            "reference_date": row.reference_date,
            "quality_breakdown": {"traceability": {
                "locator": {"points": row.verified_locator}, "source_type": {"points": row.recognized_type},
            }},
        })
    _rank_rows(rows, origins, group.conflict, None)
    return {row["source_id"]: row for row in rows}


def replay_citations(db: Session, saved: dict | None, links: list[EvidenceLink]) -> dict[int, dict]:
    if saved is None:
        return {}
    try:
        schema = ResolvedReplaySnapshot if saved.get("calculation_version") == 2 else ReplaySnapshot
        snapshot = schema.model_validate(saved)
        weights, _ = get_score_config(db, snapshot.rule_version)
        if not valid_score_weights(snapshot.weights) or snapshot.weights != weights:
            raise ValueError("Saved weights differ from their archived rule")
        groups = [_replay_group(group, weights) for group in snapshot.groups]
    except ValueError:
        return {link.id: {"replay_status": "inconsistent"} for link in links if link.credibility_score is not None}

    results = {}
    for link in links:
        if link.credibility_score is None:
            continue
        results[link.id] = {"replay_status": "inconsistent"}
        position = snapshot.citations.get(str(link.source_id))
        if position is None or position.group >= len(groups):
            continue
        row = groups[position.group].get(position.row)
        if row is None or link.score_reference_date is None or link.rule_version != snapshot.rule_version:
            continue
        stored_score = (link.score_a, link.score_s, link.score_t, link.score_d, link.credibility_score,
                        link.credibility_grade, link.score_reference_date.date())
        replayed_score = tuple(row[key] for key in ("score_a", "score_s", "score_t", "score_d", "score", "grade", "reference_date"))
        ranking = _saved_rank(row | {"citation_use": link.citation_use}, snapshot.answer_conflict)
        if stored_score == replayed_score and ranking == position.model_dump(exclude={"group", "row"}):
            results[link.id] = {"replay_status": "verified", **ranking}
    return results
