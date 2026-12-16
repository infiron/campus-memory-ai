"""Shared metadata and source preparation for experience publication."""

from datetime import datetime, time

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Experience, SourceRecord


def experience_metadata(exp: Experience) -> dict:
    return {
        "course_id": exp.course_id,
        "course_name": exp.course.name if exp.course else "",
        "school": exp.course.school if exp.course else "",
        "term": exp.term,
        "experience_date": exp.experience_date.isoformat() if exp.experience_date else None,
        "author_visibility": exp.author_visibility or "anonymous",
    }



def make_internal_source(db: Session, exp: Experience, actor_id: int | None, claim_group: str, unresolved_conflict: bool = False, major_course_change: bool = False,
                         *, date_reviewed: bool = True) -> SourceRecord:
    course = exp.course
    title = f"{course.name} · {exp.term} 课程经验（已审核）"
    author = exp.submitter.display_name if exp.author_visibility == "display_name" else "匿名贡献者"
    occurrence = datetime.combine(exp.experience_date, time.min) if exp.experience_date is not None else None
    existing = db.scalar(select(SourceRecord).where(SourceRecord.experience_id == exp.id))
    if existing:
        existing.experience_date = occurrence
        existing.experience_date_reviewed = date_reviewed
        if existing.permission == "full_text_allowed":
            existing.status = "active"
            existing.withdrawal_reason = ""
            existing.content_excerpt = exp.raw_text
        existing.link_status = "not_applicable"
        existing.claim_group = claim_group
        existing.unresolved_conflict = unresolved_conflict
        existing.major_course_change = major_course_change
        existing.term = exp.term
        existing.title = title
        existing.author = author
        return existing
    source = SourceRecord(
        source_code=f"EXP-{exp.id:04d}", experience_id=exp.id, course_id=course.id,
        title=title, author=author,
        school=course.school, course_name=course.name, term=exp.term,
        claim_group=claim_group, content_excerpt=exp.raw_text,
        permission="full_text_allowed", status="active", link_status="not_applicable",
        unresolved_conflict=unresolved_conflict, major_course_change=major_course_change,
        experience_date=occurrence, experience_date_reviewed=date_reviewed,
        created_by=actor_id, demo_data=exp.demo_data,
    )
    db.add(source)
    return source
