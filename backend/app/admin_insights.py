from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session
from typing import Annotated, Literal

from .database import get_db
from .models import AnswerRecord, Course, Experience, Feedback, SourceRecord, User, utcnow
from .security import get_current_user, require_roles
from .services.source_policy import public_source_filters


router = APIRouter(prefix="/api")
admin_role = require_roles("admin")
METRICS_DAYS = 30
AnswerID = Annotated[int, Path(ge=1, le=2**63 - 1)]


class AnswerVote(BaseModel):
    vote: Literal["helpful", "unhelpful"]


@router.put("/answers/{answer_id}/vote")
def set_answer_vote(
    answer_id: AnswerID, body: AnswerVote, db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    matched = db.execute(
        update(AnswerRecord).where(AnswerRecord.id == answer_id, AnswerRecord.user_id == user.id,
                                   AnswerRecord.deleted_at.is_(None))
        .values(helpfulness=body.vote)
    )
    if matched.rowcount != 1:
        raise HTTPException(status_code=404, detail="没有可评价的回答，请登录后重新提问。")
    db.commit()
    return {"vote": body.vote}


def active_course_experience_count(db: Session, status: str) -> int:
    return db.scalar(select(func.count(Experience.id)).where(
        Experience.status == status, Experience.course.has(Course.active.is_(True))
    ))


@router.get("/admin/metrics")
def anonymized_metrics(db: Session = Depends(get_db), _: User = Depends(admin_role)):
    now = utcnow()
    start = now - timedelta(days=METRICS_DAYS)
    recent_answer = and_(AnswerRecord.created_at.between(start, now), AnswerRecord.deleted_at.is_(None))
    gap_count = func.count(AnswerRecord.id)
    gap_rows = db.execute(
        select(Course.school, Course.name, AnswerRecord.term, gap_count)
        .select_from(AnswerRecord).outerjoin(Course, Course.id == AnswerRecord.course_id)
        .where(recent_answer, or_(
            AnswerRecord.evidence_gap.is_(True),
            and_(AnswerRecord.evidence_gap.is_(None), AnswerRecord.sufficiency == "insufficient"),
        ))
        .group_by(AnswerRecord.course_id, Course.school, Course.name, AnswerRecord.term)
        .order_by(gap_count.desc(), func.coalesce(Course.school, ""), func.coalesce(Course.name, ""),
                  func.coalesce(AnswerRecord.term, ""), AnswerRecord.course_id)
    )
    vote_counts = dict(db.execute(
        select(AnswerRecord.helpfulness, gap_count).where(recent_answer).group_by(AnswerRecord.helpfulness)
    ).all())
    feedback_rows = db.execute(
        select(Feedback.category, func.count(Feedback.id))
        .where(Feedback.created_at.between(start, now)).group_by(Feedback.category).order_by(Feedback.category)
    )
    return {
        "published_experiences": active_course_experience_count(db, "published"),
        "pending_review": active_course_experience_count(db, "pending_review"),
        "feedback_total": db.scalar(select(func.count(Feedback.id))),
        "feedback_pending": db.scalar(select(func.count(Feedback.id)).where(
            Feedback.status.in_(["pending", "needs_more_evidence"])
        )),
        "active_permitted_sources": db.scalar(select(func.count(SourceRecord.id)).where(
            *public_source_filters(include_link_only=False)
        )),
        "window_days": METRICS_DAYS,
        "answer_votes": {"helpful": vote_counts.get("helpful", 0), "unhelpful": vote_counts.get("unhelpful", 0),
                         "unrated": vote_counts.get(None, 0)},
        "feedback_by_category": [{"category": category, "count": count} for category, count in feedback_rows],
        "knowledge_gaps": [{"school": school, "course_name": name, "term": term, "count": count}
                           for school, name, term, count in gap_rows],
        "privacy_note": "仅显示聚合数量，不展示问题原文、反馈内容或账号信息。",
    }
