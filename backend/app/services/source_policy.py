from sqlalchemy import and_, func, inspect, or_, select

from ..models import Course, Experience, SourceRecord
from .automatic_publication import automatic_publication_blocked


ALLOWED_RAG_PERMISSIONS = {"abstract_allowed", "full_text_allowed"}
VISIBLE_PERMISSIONS = ALLOWED_RAG_PERMISSIONS | {"link_only"}


def public_source_filters(*, include_link_only: bool = True, include_reposts: bool = False):
    permissions = VISIBLE_PERMISSIONS if include_link_only else ALLOWED_RAG_PERMISSIONS
    filters = [
        SourceRecord.status == "active",
        ~automatic_publication_blocked(SourceRecord.experience_id),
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


def source_content_unavailable_reason(source: SourceRecord) -> str | None:
    if source.status != "active":
        return "来源当前未启用。"
    if source.permission not in ALLOWED_RAG_PERMISSIONS:
        return "当前许可不允许访问正文。"
    if source.duplicate_of_id is not None:
        return "转载来源请查阅原始记录。"
    if source.url and source.link_status == "invalid":
        return "外部链接当前失效。"
    if source.course_id is not None and (not source.course or not source.course.active):
        return "关联课程当前不可用。"
    if source.experience_id is not None:
        experience = source.experience
        if not experience or experience.status != "published" or not experience.course or not experience.course.active:
            return "关联经验当前未发布或课程不可用。"
    if source.experience_id is not None:
        state = inspect(source, raiseerr=False)
        session = state.session if state is not None else None
        if session is not None and session.scalar(select(automatic_publication_blocked(source.experience_id))):
            return "支持自动发布的证据已变更，经验等待人工复核。"
    if not (source.content_excerpt or "").strip():
        return "来源当前没有可用正文。"
    return None


def can_use_as_evidence(source: SourceRecord) -> bool:
    return source_content_unavailable_reason(source) is None
