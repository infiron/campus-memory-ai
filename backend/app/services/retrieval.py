from collections.abc import Callable
from datetime import datetime, timezone
import re
from .embeddings import semantic_similarity_map
from .ai import evidence_excerpt
from . import qa_matching as qm
from .attachment_publication import published_documents, citation_pointer
from .claim_review import comparison_text, independent_groups, known_term, source_scope
from .input_policy import privacy_warnings
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload
from ..models import SourceRecord, Experience, Course
from .scoring import ScoreRun, score_formula, score_source, get_score_config, source_occurrence_date
from .source_policy import (
    ALLOWED_RAG_PERMISSIONS, ai_evidence_filters, can_use_as_evidence, public_source_filters,
    source_content_unavailable_reason,
)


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


def source_dict(
    db: Session, source: SourceRecord, include_content: bool = True, *, score_run: ScoreRun | None = None,
) -> dict:
    if score_run is None:
        weights, version = get_score_config(db)
        score_run = ScoreRun(weights, version, datetime.now(timezone.utc))
    score = score_source(db, source, score_run.weights, score_run.version, score_run.now, groups=score_run.groups)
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
        "rule_version": score_run.version,
        "score_reference_date": score.get("score_reference_date"),
        "score_formula": score_formula(score_run.weights),
    }
    if source.permission == "link_only":
        result["permission_note"] = "该来源仅允许展示链接；平台不展示/处理其正文，不参与内容评分或AI生成。"
    unavailable_reason = source_content_unavailable_reason(source)
    if unavailable_reason:
        result["content_unavailable_reason"] = unavailable_reason
    if include_content and unavailable_reason is None:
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
    documents = published_documents(db, [source.id for source in candidates])
    course_school = _course_school(db, course_id)
    query = (query or "").strip().lower()
    term = (term or "").strip()
    q_tokens = tokenize(query)
    weights, version = get_score_config(db)
    score_run = ScoreRun(weights, version, datetime.now(timezone.utc))
    results = []
    for source in candidates:
        if course_id and source.course_id != course_id:
            continue
        if not _matches_course_school(source, course_id, course_school):
            continue
        if term and (source.term or "").strip() != term:
            continue
        docs = documents.get(source.id, [])
        content = source_content(source) + " " + source.source_code
        if docs:
            content += " " + " ".join(doc["filename"] + " " + doc["text"] for doc in docs)
        score = 1.0
        if query:
            matched = q_tokens & tokenize(content)
            score = len(matched) / max(len(q_tokens), 1)
            # Literal matches also support queries that produce no tokens.
            if query in content.lower():
                score += 0.35
            if score <= 0:
                continue
        item = source_dict(db, source, score_run=score_run)
        item["relevance"] = round(score, 3)
        item["navigation_only"] = source.permission == "link_only"
        item["public_attachment_count"] = len(docs)
        if docs:
            matched_docs = [doc for doc in docs if not query or query in
                            (doc["filename"] + " " + doc["text"]).lower()
                            or q_tokens & tokenize(doc["filename"] + " " + doc["text"])]
            item["public_originals"] = [{key: doc[key] for key in ("attachment_id", "filename", "original")}
                                        for doc in docs if "original" in doc]
            item["matched_attachments"] = [
                {"attachment_id": doc["attachment_id"], "filename": doc["filename"],
                 "excerpt": _document_preview(doc["text"], query, q_tokens),
                 **({"original": doc["original"]} if "original" in doc else {})}
                for doc in matched_docs]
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


def _document_preview(text, query, tokens):
    size = 260
    lower = text.lower()
    start = lower.find(query) if query else 0
    if start < 0:
        positions = [lower.find(token) for token in sorted(tokens, key=lambda t: (-len(t), t))]
        start = next((pos for pos in positions if pos >= 0), 0)
    start = max(0, start - 70)
    return ("…" if start else "") + text[start:start + size] + ("…" if start + size < len(text) else "")


def _content_words(value: str, metadata: list[str]) -> tuple[set[str], set[str]]:
    stripped = qm.remove_scope(value, metadata)
    focus = qm.focus_text(value, metadata)
    return tokenize(stripped), {word for word in tokenize(focus) if len(word) >= 2 and word not in qm.GENERIC}


def _passage_windows(text):
    """Yield bounded, exact spans throughout the complete permitted text."""
    for paragraph in re.finditer(r"[^。！？!?；;\n]+[。！？!?；;]?", text):
        original = paragraph.group()
        for offset in range(0, len(original), 760):
            window = original[offset:offset + 960]
            if not window.strip():
                continue
            quote = window.strip()
            start = paragraph.start() + offset + len(window) - len(window.lstrip())
            yield quote, start, start + len(quote)


def _representative(text):
    # Prefer an informative document line instead of a bare first heading.
    fallback = None
    for quote, start, end in _passage_windows(text):
        if fallback is None:
            fallback = (quote, start, end)
        if len(quote) >= 8 and not privacy_warnings(quote):
            return quote, start, end
    return fallback


def _best_passage(question: str, excerpt: str, metadata: list[str], historical: bool, *, strict=False) -> tuple[str, float] | None:
    """Combine keyword overlap, short substantive phrases and same-concept aliases.

    Metadata identifies scope only. It cannot make an unrelated passage answer
    a specific question. Official questions retain the conservative gate.
    """
    query_words, query_focus = _content_words(question, metadata)
    clean = qm.remove_scope(question, metadata)
    query_segments = qm.segments(qm.focus_text(question, metadata))
    aliases = qm.alias_hits(clean)
    if historical and not query_focus:
        representative = _representative(excerpt)
        return (representative[0], 1.0) if representative else None
    if not query_words and not aliases:
        return None
    broad_review = not query_focus and bool(re.search(r"复习|备考|练习|期末|\breview\b", clean))
    best = None
    for passage, _, _ in _passage_windows(excerpt):
        words, focus = _content_words(passage, metadata)
        normalized_passage = qm.remove_scope(passage, metadata)
        if broad_review and re.search(r"复习|备考|练习|笔记|错题|期末|\breview\b", normalized_passage):
            return passage, 1.0
        matches = (query_focus & focus) if query_focus else (query_words & words)
        matches -= qm.GENERIC
        equivalent = {index for index in aliases if any(qm.contains(normalized_passage, alias) for alias in qm.TOPIC_ALIASES[index])}
        # Entire substantive fragments (including two-character Chinese
        # keywords and acronyms) may match without an arbitrary n-gram count.
        exact = {word for word in query_segments if qm.contains(normalized_passage, word)}
        if strict:
            if not matches or (query_focus and len(query_focus) > 1 and len(matches) < 2
                               and not any(len(word) >= 3 for word in matches)):
                continue
        elif not (equivalent or exact or (matches and
                (len(matches) >= 2 or any(len(word) >= 3 for word in matches) or len(query_focus) == 1))):
            continue
        coverage = len(matches) / max(1, len(query_focus or query_words))
        if not strict:
            if equivalent:
                coverage = max(coverage, 0.62 + 0.30 * len(equivalent) / max(1, len(aliases)))
            if exact:
                coverage = max(coverage, 0.68 + 0.30 * len(exact) / max(1, len(query_segments)))
        if best is None or coverage > best[1]:
            best = passage, min(1.0, coverage)
    return best


def _best_document_passage(question, document, metadata, historical):
    match = _best_passage(question, document["text"], metadata, historical)
    if match is None:
        return None
    quote, score = match
    pos = document["text"].find(quote)
    if pos < 0:
        return None
    return quote, score, citation_pointer(document, pos, pos + len(quote))


def _document_overview(document):
    representative = _representative(document["text"])
    if representative is None:
        return None
    quote, start, end = representative
    return quote, 0.85, citation_pointer(document, start, end)


def _file_discovery(question, document, metadata):
    # Match a requested document name, without asserting that a filename
    # proves a substantive fact. Only published document metadata is used.
    name = qm.normalize(document["filename"])
    basename = re.sub(r"\.(txt|docx|pdf|png|jpe?g|webp)$", "", name)
    focus = qm.remove_scope(question, metadata).strip(" ?？。！!　")
    focus = re.sub(r"^(?:请|帮我|查找|搜索|检索|查阅|找一下|找|打开|下载|查看|提供)+", "", focus).strip()
    if len(basename) >= 3 and (name == focus or basename == focus or qm.contains(focus, name)):
        return _document_overview(document)
    return None



def _citation_scope(source: SourceRecord, item: dict, term: str | None, historical: bool) -> tuple[str, str]:
    supplemental = []
    context = []
    scope = source_scope(source)
    general_advice = scope is not None and scope[1] == "general_advice"
    if historical:
        supplemental.append("此为旧学期资料；请核查课程版本或当前官方来源，当前适用性无法确认")
    if not known_term(source.term):
        if general_advice and not historical:
            context.append("仅作已核查的一般建议，不能证明某个学期的安排")
        else:
            supplemental.append("该来源未注明适用学期，不能独立证明指定学期的安排")
    elif term and comparison_text(source.term) != comparison_text(term) and general_advice:
        context.append("已核查为跨学期一般建议，不能证明指定学期的安排")
    if item["score"] is None:
        supplemental.append("资料的出处或适用范围不足以评分")
    elif item["score"] < 60:
        supplemental.append("可信度低于 60，仅供补充参考")
    timing = item.get("timeliness") or {}
    if timing.get("major_course_change"):
        supplemental.append("课程曾有重大变化，请核对当前课程安排")
    if timing.get("elapsed_months") is not None and timing["elapsed_months"] > 24:
        context.append("资料日期较早")
    return ("supplement" if supplemental else "primary"), "；".join(supplemental + context)


async def retrieve_evidence(
    db: Session, question: str, course_id: int | None = None, term: str | None = None, limit: int = 6,
    *, official_only: bool = False, historical: bool = False, score_run: ScoreRun | None = None,
    validate_candidates: Callable[[list[int]], set[int]] | None = None,
) -> list[dict]:
    from . import qa_claim_evidence

    pilot = qa_claim_evidence.enabled()
    if pilot:
        validate_candidates = validate_candidates or (lambda ids: set(ids))
        candidates = qa_claim_evidence.scan(db, course_id, term)
    else:
        candidates = _query_base(db, for_ai=True)
    course_school = _course_school(db, course_id)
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
        if term and comparison_text(source.term) != comparison_text(term):
            scope = source_scope(source)
            if official_only or historical or (known_term(source.term) and (scope is None or scope[1] != "general_advice")):
                continue
        excerpt = (source.content_excerpt or "").strip()
        if excerpt and not privacy_warnings(excerpt) and not privacy_warnings(source.term):
            eligible.append((source, excerpt))

    selected_course = db.get(Course, course_id) if db is not None and course_id else None
    overview = bool(selected_course and not official_only and not historical and
                    qm.course_overview(question, [selected_course.name, selected_course.code, selected_course.school, term]))
    if overview and term:
        eligible = [(source, excerpt) for source, excerpt in eligible if comparison_text(source.term) == comparison_text(term)]
    documents = published_documents(db, [source.id for source, _ in eligible]) if db is not None else {}
    if eligible and validate_candidates is not None:
        current = validate_candidates([source.id for source, _ in eligible])
        eligible = [(source, excerpt) for source, excerpt in eligible if source.id in current]

    # Embeddings can reorder supported passages, but cannot supply textual support on their own.
    # Preserve the existing bounded, permissioned model input. Local lexical
    # matching below can inspect full text, including the last sentence.
    inputs = [(source.id, evidence_excerpt({"content_excerpt": excerpt})) for source, excerpt in eligible[:80]]
    semantic_scores = await semantic_similarity_map(question, inputs) if inputs and not (historical or pilot or overview) else {}
    claim_hits = qa_claim_evidence.associations(db, eligible, question, term, historical, score_run) if pilot and not overview else {}
    origins = independent_groups([source for source, _ in eligible
                                  if (source.claim_review or {}).get("origin") == "independent"])
    primary = []
    supplements = []
    for source, excerpt in eligible:
        metadata = [source.course_name, source.term, course_school, source.school, term, selected_course.code if selected_course else None]
        claim = claim_hits.get(source.id)
        discovery = False
        rep = _representative(excerpt) if overview else None
        match = (rep[0], 0.6) if rep else (claim["quote"], claim["lexical"]) if claim else _best_passage(
            question, excerpt, metadata, historical, strict=official_only)
        document_match = None
        # Do not extend document contents to an unrequested school or other term.
        if not official_only and not claim and (not term or comparison_text(source.term) == comparison_text(term)):
            for document in documents.get(source.id, []):
                candidate = _document_overview(document) if overview else _best_document_passage(question, document, metadata, historical)
                if candidate and (document_match is None or candidate[1] > document_match[1]):
                    document_match = candidate
            if not match and not document_match and not historical and not overview:
                for document in documents.get(source.id, []):
                    candidate = _file_discovery(question, document, metadata)
                    if candidate:
                        document_match, discovery = candidate, True
                        break
        use_document = document_match is not None and (match is None or document_match[1] > match[1])
        if use_document:
            passage, lexical, pointer = document_match
        elif match is not None:
            passage, lexical = match
        else:
            continue
        semantic = None if use_document else semantic_scores.get(source.id)
        relevance = lexical if semantic is None else 0.75 * lexical + 0.25 * semantic
        item = source_dict(db, source, score_run=score_run)
        citation_use, note = _citation_scope(source, item, term, historical)
        scope = source_scope(source)
        agreement = item.get("agreement") or {}
        conflict = source.unresolved_conflict or bool(agreement.get("ai_assessment") and
                                                     agreement.get("unresolved_conflict"))
        item.update(answer_excerpt=passage, relevance=round(relevance, 3), citation_use=citation_use,
                    scope_note=note, unresolved_conflict=conflict,
                    comparison_scope=(source.school, source.course_id, scope) if scope else None,
                    independent_origin=origins.get(source.id))
        if use_document:
            item["_attachment_citation"] = pointer
            item["_attachment_pilot"] = pilot
            item["independent_origin"] = None
            item["scope_note"] = "；".join(filter(None, (note, "审核附件：" + pointer["filename"] +
                "（来源评分沿用关联经验，附件不单独计分或算作独立证据）")))
        elif pilot:
            qa_claim_evidence.prepare(item, source, claim, lexical, question, term)
        if overview or discovery:
            item["citation_use"] = "supplement"
            item["independent_origin"] = None
            item["scope_note"] = "；".join(filter(None, (item["scope_note"],
                "课程资料概览，仅供查阅，不代表当前学期的正式规定" if overview else
                "按文件名找到资料，仅供查阅，未确认正文直接回答问题")))
            if overview:
                item["_qa_overview"] = True
        elif not official_only and not historical and not pilot:
            item["_qa_topic_match"] = True
        (primary if item["citation_use"] == "primary" else supplements).append(item)
    if overview:
        # Broader source discovery presents up to six distinct parent sources,
        # with approved documents prioritized, without claiming corroboration.
        return sorted((item for item in supplements if not item.get("_qa_reject")),
                      key=lambda item: (-int("_attachment_citation" in item), -(item["score"] or 0), item["id"]))[:limit]
    if pilot:
        return await qa_claim_evidence.order(question, primary + supplements, validate_candidates, limit)
    if re.search(r"(?:说法|建议|经验|资料).{0,8}(?:不同|相反|冲突|矛盾|分歧)", question):
        scoped_conflicts = {item["comparison_scope"] for item in primary + supplements
                            if item["unresolved_conflict"] and item["comparison_scope"]}
        if scoped_conflicts:
            primary = [item for item in primary if item["comparison_scope"] in scoped_conflicts]
            supplements = [item for item in supplements if item["comparison_scope"] in scoped_conflicts]
    for rows in (primary, supplements):
        rows.sort(key=lambda item: (-item["relevance"], -(item["score"] or 0), item["id"]))
    supplementary = supplements[:min(2 if primary or historical or official_only else limit, limit)]
    return primary[:max(0, limit - len(supplementary))] + supplementary
