import re
from .embeddings import semantic_similarity_map
from .ai import evidence_excerpt
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload
from ..models import SourceRecord, Experience, Course
from .scoring import score_source, get_score_config, source_occurrence_date
from .source_policy import ALLOWED_RAG_PERMISSIONS, ai_evidence_filters, can_use_as_evidence, public_source_filters


def tokenize(text: str) -> set[str]:
    text = (text or "").lower()
    stopwords = {"课程", "经验", "来源", "资料", "内容", "答案", "回答", "问题", "如何", "怎么", "什么", "哪些", "哪个", "请问", "请", "说明", "解释", "告诉", "一下", "关于", "这个", "那个", "可以", "是不是", "是否", "细则", "特殊", "方面", "相关", "帮助", "信息", "总结", "所有"}
    tokens = set(re.findall(r"[a-z0-9_]{2,}", text))
    for chunk in re.findall(r"[\u4e00-\u9fff]+", text):
        if len(chunk) <= 4:
            tokens.add(chunk)
        for size in (2, 3):
            for i in range(max(0, len(chunk) - size + 1)):
                tokens.add(chunk[i:i+size])
    return {item for item in tokens if item.strip() and item not in stopwords}


def source_content(source: SourceRecord) -> str:
    pieces = [source.title, source.course_name, source.term]
    if source.permission in ALLOWED_RAG_PERMISSIONS:
        pieces.append(source.content_excerpt)
    if source.experience and source.permission == "full_text_allowed":
        pieces.extend([source.experience.raw_text, source.experience.difficulty, source.experience.assignments, source.experience.assessment, source.experience.advice])
    return " ".join(piece or "" for piece in pieces)


def source_dict(db: Session, source: SourceRecord, include_content: bool = True) -> dict:
    weights, version = get_score_config(db)
    score = score_source(db, source, weights, version)
    occurrence = None
    if source.experience_id is None or score.get("timeliness") is not None:
        occurrence = source_occurrence_date(source)
    result = {
        "id": source.id,
        "source_code": source.source_code,
        "experience_id": source.experience_id,
        "title": source.title,
        "author": source.author,
        "organization": source.organization,
        "url": source.url,
        "link_status": source.link_status if source.url else "not_applicable",
        "link_status_note": ({"unchecked": "链接待核验。AI 问答引用外部来源须先核验链接和内容使用许可。", "verified": "链接已由管理员核验。", "invalid": "链接已标记失效，已从公开检索与AI回答中移除。", "demo_placeholder": "演示占位链接，仅供浏览演示。", "not_applicable": "平台内部稳定记录，无外部链接。"}.get(source.link_status if source.url else "not_applicable", "链接状态未知。")),
        "source_type": source.source_type,
        "school": source.school,
        "course_id": source.course_id,
        "course_name": source.course_name,
        "term": source.term,
        "claim_group": source.claim_group,
        "permission": source.permission,
        "status": source.status,
        "duplicate_of_id": source.duplicate_of_id,
        "duplicate_of_code": source.duplicate_of.source_code if source.duplicate_of else None,
        "demo_data": source.demo_data,
        "published_at": source.published_at.isoformat() if source.published_at else None,
        "experience_date": occurrence.isoformat() if occurrence else None,
        "timeliness": score.get("timeliness"),
        "agreement": score.get("agreement"),
        "quality_breakdown": score.get("quality_breakdown"),
        "score": score.get("score"),
        "grade": score.get("grade"),
        "score_a": score.get("score_a"),
        "score_s": score.get("score_s"),
        "score_t": score.get("score_t"),
        "score_d": score.get("score_d"),
        "most_credible": score.get("most_credible", False),
        "tied_for_first": score.get("tied_for_first", False),
        "ranking": score.get("ranking"),
        "independent_candidates": score.get("independent_candidates", 0),
        "limitations": score.get("limitations", []),
        "rule_version": score.get("rule_version", version),
    }
    if source.permission == "link_only":
        result["permission_note"] = "该来源仅允许展示链接；平台不展示/处理其正文，不参与内容评分或AI生成。"
    if include_content and source.permission in ALLOWED_RAG_PERMISSIONS:
        result["content_excerpt"] = source.content_excerpt or ""
        if source.experience and source.permission == "full_text_allowed":
            result["raw_text"] = source.experience.raw_text
            result["structured"] = {
                "difficulty": source.experience.difficulty,
                "assignments": source.experience.assignments,
                "assessment": source.experience.assessment,
                "advice": source.experience.advice,
            }
    return result


def _query_base(db: Session, *, for_ai: bool = False):
    filters = ai_evidence_filters() if for_ai else public_source_filters()
    stmt = select(SourceRecord).options(joinedload(SourceRecord.experience), joinedload(SourceRecord.duplicate_of)).where(
        *filters
    )
    return db.scalars(stmt).all()


def _course_school(db: Session, course_id: int | None) -> str | None:
    """Return the school of the selected course, or None when no course is selected."""
    if not course_id:
        return None
    course = db.get(Course, course_id)
    return course.school if course else None


def _matches_course_school(source: SourceRecord, course_id: int | None, course_school: str | None) -> bool:
    """跨校资料不能作为本校课程事实证据：来源学校必须与所选课程学校一致。

    来源学校为空且无法确认适用范围的资料也不得作为该课程事实证据。
    M2 这类外部作者但资料明确针对本校课程（school 设为本校）的来源仍按本校范围处理。
    """
    if not course_id or not course_school:
        return True
    return bool(source.school) and source.school == course_school


def search_sources(
    db: Session, course_id: int | None = None, term: str | None = None,
    query: str | None = None, limit: int = 50, *, page: int = 1,
) -> dict:
    candidates = _query_base(db)
    course_school = _course_school(db, course_id)
    query = (query or "").strip().lower()
    term = (term or "").strip()
    q_tokens = tokenize(query)
    results = []
    for source in candidates:
        if course_id and source.course_id != course_id:
            continue
        if not _matches_course_school(source, course_id, course_school):
            continue
        if term and (source.term or "").strip() != term:
            continue
        content = source_content(source)
        score = 1.0
        if query:
            matched = q_tokens & tokenize(content)
            score = len(matched) / max(len(q_tokens), 1)
            # Literal matches also support queries that produce no tokens.
            if query in content.lower():
                score += 0.35
            if score <= 0:
                continue
        item = source_dict(db, source)
        item["relevance"] = round(score, 3)
        item["navigation_only"] = source.permission == "link_only"
        results.append(item)
    results.sort(key=lambda item: (-item["relevance"], -(item["score"] or 0), item["id"]))
    page_size = max(1, min(limit, 100))
    total = len(results)
    total_pages = (total + page_size - 1) // page_size
    current_page = min(page, max(total_pages, 1))
    start = (current_page - 1) * page_size
    page_results = results[start:start + page_size]
    return {
        "results": page_results, "count": len(page_results), "total": total,
        "page": current_page, "page_size": page_size, "total_pages": total_pages,
    }


async def retrieve_evidence(
    db: Session, question: str, course_id: int | None = None, term: str | None = None, limit: int = 6,
    *, official_only: bool = False,
) -> list[dict]:
    candidates = _query_base(db, for_ai=True)
    course_school = _course_school(db, course_id)
    q_tokens = tokenize(question or "")
    eligible = []
    for source in candidates:
        if not can_use_as_evidence(source) or (source.url and source.link_status != "verified"):
            continue
        if official_only and (not source.official or not source.current_official_fact or source.major_course_change):
            continue
        if course_id and source.course_id != course_id:
            continue
        if not _matches_course_school(source, course_id, course_school):
            continue
        source_term = (source.term or "").strip()
        if term and (source_term or official_only) and source_term != term.strip():
            continue
        eligible.append(source)

    # Send only the same licensed excerpt available to the answer generator.
    # Apply the candidate cap after filtering, never to unqualified records.
    embedding_inputs = [
        (source.id, evidence_excerpt({"content_excerpt": source.content_excerpt}))
        for source in eligible if (source.content_excerpt or "").strip()
    ][:80]
    semantic_scores = await semantic_similarity_map(question or "", embedding_inputs) if embedding_inputs else {}
    scored = []
    for source in eligible:
        scope_words = tokenize(f"{source.course_name} {source.term or ''}")
        content_query = q_tokens - scope_words
        content_terms = tokenize(source_content(source)) - scope_words
        overlap = len(content_query & content_terms) / max(len(content_query), 1)
        semantic = semantic_scores.get(source.id)
        if overlap == 0 and (semantic is None or semantic < 0.28):
            continue
        course_bonus = 0.25 if course_id and source.course_id == course_id else 0.0
        term_bonus = 0.15 if term and (source.term or "").strip() == term.strip() else 0.0
        relevance = (0.55 * overlap + 0.45 * semantic if semantic is not None else overlap) + course_bonus + term_bonus
        item = source_dict(db, source)
        item["relevance"] = round(relevance, 3)
        item["unresolved_conflict"] = source.unresolved_conflict
        if term and not source.term:
            item["scope_note"] = "该来源未注明适用学期，不能独立证明特定学期的安排。"
        scored.append(item)
    scored.sort(key=lambda item: (-item["relevance"], -(item["score"] or 0)))
    return scored[:limit]
