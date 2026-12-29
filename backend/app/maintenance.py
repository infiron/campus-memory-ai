from collections import defaultdict
from itertools import islice
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from .database import get_db
from .audit_privacy import domain_details, record_domain_details
from .models import OperationLog, SourceRecord, User, utcnow
from .security import require_roles
from .services.retrieval import source_dict, tokenize
from .services.scoring import source_date_basis
from .services.source_policy import can_use_as_evidence


router = APIRouter(prefix="/api/admin/maintenance")
maintenance_role = require_roles("admin", "reviewer")
RESULT_LIMIT = 200
HISTORY_LIMIT = 25
SIMILARITY_THRESHOLD = 0.55
EXPIRY_DAYS = 730
AUDIT_ACTION = "maintenance.review"
AUDIT_TARGET = "maintenance_candidate"
SOURCE_ID_PATTERN = r"[1-9][0-9]{0,18}"
CandidateID = Annotated[str, Path(pattern=rf"^(?:(?:expiry_review|unknown_date):{SOURCE_ID_PATTERN}|possible_duplicate:{SOURCE_ID_PATTERN}:{SOURCE_ID_PATTERN})$")]


class MaintenanceReview(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    decision: Literal["maintained", "needs_more_evidence", "follow_up"]
    reason: str = Field(min_length=2, max_length=2000)


def active_sources():
    return select(SourceRecord).options(joinedload(SourceRecord.course)).where(
        SourceRecord.status == "active", SourceRecord.duplicate_of_id.is_(None)
    )


def course_scope(source):
    school = source.course.school if source.course else source.school
    course = source.course.name if source.course else source.course_name
    return school.strip().casefold(), course.strip().casefold()


def comparison_tokens(source):
    if can_use_as_evidence(source) and all(course_scope(source)):
        return tokenize(f"{source.title} {source.content_excerpt}".lower())
    return set()


def title_fields(source):
    return {"source_id": source.id, "source_code": source.source_code, "title": source.title}


def date_candidate(source, now):
    fields = title_fields(source)
    date, date_basis = source_date_basis(source)
    if date is None:
        return {**fields, "candidate_id": f"unknown_date:{source.id}", "type": "unknown_date",
                "reason": "未登记经历日期或发布日期，请人工核查。"}
    if (now - date).days >= EXPIRY_DAYS:
        basis = "经历日期" if date_basis == "experience_date" else "发布日期"
        return {**fields, "candidate_id": f"expiry_review:{source.id}", "type": "expiry_review",
                "reason": f"{basis}为 {date.date().isoformat()}，距今至少 {EXPIRY_DAYS} 天，请核查适用性。"}
    return None


def duplicate_candidate(left, right, left_tokens, right_tokens):
    if not left_tokens or not right_tokens or course_scope(left) != course_scope(right):
        return None
    if left.course_id and right.course_id and left.course_id != right.course_id:
        return None
    similarity = len(left_tokens & right_tokens) / len(left_tokens | right_tokens)
    if similarity < SIMILARITY_THRESHOLD:
        return None
    return {
        **title_fields(left), "candidate_id": f"possible_duplicate:{left.id}:{right.id}",
        "type": "possible_duplicate", "other_source_id": right.id, "other_source_code": right.source_code,
        "other_title": right.title, "similarity": round(similarity, 3),
        "reason": "同校同课程的获准内容相似，请比较原文、出处、独立性和适用范围。",
    }


def generate_candidates(sources, now):
    groups = defaultdict(list)
    tokens = {}
    for source in sources:
        tokens[source.id] = comparison_tokens(source)
        if tokens[source.id]:
            groups[course_scope(source)].append(source)
    positions = {source.id: index for group in groups.values() for index, source in enumerate(group)}

    for source in sources:
        if candidate := date_candidate(source, now):
            yield candidate
        if not tokens[source.id]:
            continue
        group = groups[course_scope(source)]
        for index in range(positions[source.id] + 1, len(group)):
            other = group[index]
            if candidate := duplicate_candidate(source, other, tokens[source.id], tokens[other.id]):
                yield candidate


def current_candidate(db, candidate_id):
    kind, *parts = candidate_id.split(":")
    source_ids = [int(part) for part in parts]
    if source_ids != sorted(set(source_ids)) or source_ids[-1] > 2**63 - 1:
        raise HTTPException(status_code=404, detail="维护候选不存在")
    sources = db.scalars(active_sources().where(SourceRecord.id.in_(source_ids)).order_by(SourceRecord.id)).all()
    candidate = None
    if len(sources) == len(source_ids):
        if kind == "possible_duplicate":
            left, right = sources
            candidate = duplicate_candidate(left, right, comparison_tokens(left), comparison_tokens(right))
        else:
            candidate = date_candidate(sources[0], utcnow())
    if candidate is None or candidate["candidate_id"] != candidate_id:
        raise HTTPException(status_code=409, detail="此候选已不符合当前规则，请重新生成列表。")
    return candidate, sources


def serialize_review(db, log):
    details = domain_details(db, log)
    return {"id": log.id, "actor_id": log.actor_id, "created_at": log.created_at.isoformat() + "Z",
            "decision": details["decision"], "reason": details["reason"]}


@router.get("/candidates")
def list_candidates(db: Session = Depends(get_db), _: User = Depends(maintenance_role)):
    sources = db.scalars(active_sources().order_by(SourceRecord.id)).all()
    generated_at = utcnow()
    candidates = list(islice(generate_candidates(sources, generated_at), RESULT_LIMIT + 1))
    return {
        "results": candidates[:RESULT_LIMIT], "limit": RESULT_LIMIT, "has_more": len(candidates) > RESULT_LIMIT,
        "sources_checked": len(sources), "generated_at": generated_at.isoformat() + "Z",
        "note": "检查有效且未登记为转载的来源，按来源 ID、日期提示、配对来源 ID 排序。无自动合并、覆盖、删除行为。",
    }


@router.get("/candidates/{candidate_id}")
def get_candidate(candidate_id: CandidateID, db: Session = Depends(get_db), _: User = Depends(maintenance_role)):
    _, sources = current_candidate(db, candidate_id)
    rows = db.scalars(
        select(OperationLog).where(
            OperationLog.action == AUDIT_ACTION,
            OperationLog.target_type == AUDIT_TARGET,
            OperationLog.target_id == candidate_id,
        ).order_by(OperationLog.id.desc()).limit(HISTORY_LIMIT + 1)
    ).all()
    return {"sources": [source_dict(db, source) for source in sources],
            "reviews": [serialize_review(db, log) for log in rows[:HISTORY_LIMIT]],
            "history_limit": HISTORY_LIMIT, "has_more": len(rows) > HISTORY_LIMIT}


@router.post("/candidates/{candidate_id}/reviews", status_code=201)
def record_review(
    candidate_id: CandidateID, body: MaintenanceReview, db: Session = Depends(get_db),
    user: User = Depends(maintenance_role),
):
    candidate, sources = current_candidate(db, candidate_id)
    if any(source.experience and source.experience.submitter_id == user.id for source in sources):
        raise HTTPException(403, "不能复核本人提交的经验。")
    log = OperationLog(
        actor_id=user.id, action=AUDIT_ACTION, target_type=AUDIT_TARGET, target_id=candidate_id,
        details={"candidate": candidate, **body.model_dump()},
    )
    db.add(log)
    record_domain_details(db, log, log.details)
    review = serialize_review(db, log)
    db.commit()
    return review
