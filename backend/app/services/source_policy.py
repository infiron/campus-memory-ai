from sqlalchemy import and_, func, or_

from ..models import Course, Experience, SourceRecord


ALLOWED_RAG_PERMISSIONS = {"abstract_allowed", "full_text_allowed"}
VISIBLE_PERMISSIONS = ALLOWED_RAG_PERMISSIONS | {"link_only"}


def public_source_filters(*, include_link_only: bool = True, include_reposts: bool = False):
    permissions = VISIBLE_PERMISSIONS if include_link_only else ALLOWED_RAG_PERMISSIONS
    filters = [
        SourceRecord.status == "active",
        SourceRecord.permission.in_(permissions),
        or_(SourceRecord.url == "", SourceRecord.link_status != "invalid"),
        or_(SourceRecord.experience_id.is_(None), SourceRecord.experience.has(
            and_(Experience.status == "published", Experience.course.has(Course.active.is_(True)))
        )),
        or_(SourceRecord.course_id.is_(None), SourceRecord.course.has(Course.active.is_(True))),
    ]
    if not include_reposts:
        filters.append(SourceRecord.duplicate_of_id.is_(None))
    if not include_link_only:
        filters.append(func.length(func.trim(SourceRecord.content_excerpt)) > 0)
    return filters


def ai_evidence_filters():
    return [
        *public_source_filters(include_link_only=False),
        or_(SourceRecord.url == "", SourceRecord.link_status == "verified"),
    ]


def can_use_as_evidence(source: SourceRecord) -> bool:
    return bool(
        source and source.status == "active" and source.permission in ALLOWED_RAG_PERMISSIONS
        and source.duplicate_of_id is None and not (source.url and source.link_status == "invalid")
        and (source.content_excerpt or "").strip()
        and (source.experience_id is None or (source.experience and source.experience.status == "published"))
    )
