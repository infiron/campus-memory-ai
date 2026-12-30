"""Validated claim passages for the default-off synthetic Q&A pilot."""

import asyncio
from collections import OrderedDict
from threading import BoundedSemaphore
from urllib.parse import urlsplit

import httpx
from sqlalchemy import case, select
from sqlalchemy.orm import joinedload

from ..config import settings
from ..models import Course, SourceRecord
from . import ai_credibility, ai_review
from .ai_review_claims import canonical_term, classify
from .ai_review_retrieval import ClaimPassage
from .input_policy import privacy_warnings
from .ollama_embeddings import OllamaEmbeddings
from .retrieval import _best_passage
from .source_policy import ai_evidence_filters

SCAN_LIMIT = 160
RERANK_LIMIT = 21
EMBED_DEADLINE = 3.0
_embeddings = BoundedSemaphore(2)
_cache = OrderedDict()


def enabled():
    return (settings.ai_qa_claim_evidence and settings.seed_demo_data
            and settings.app_env.lower() in {"development", "test"})


def scan(db, course_id, term):
    query = select(SourceRecord).options(joinedload(SourceRecord.experience),
        joinedload(SourceRecord.duplicate_of)).where(SourceRecord.demo_data.is_(True), *ai_evidence_filters())
    if course_id is not None:
        query = query.where(SourceRecord.course_id == course_id, SourceRecord.school ==
                            select(Course.school).where(Course.id == course_id).scalar_subquery())
    if term:
        query = query.order_by(case((SourceRecord.term == term, 0), else_=1))
    return db.scalars(query.order_by(SourceRecord.id).limit(SCAN_LIMIT)).all()


def _bindings(db, target, version):
    if target.experience is None or target.experience.status != "published" or not ai_credibility.enabled(target.experience):
        return
    context, _ = ai_credibility._assessment(db, target.experience)
    if context is None or not target.demo_data or ai_credibility._quality_blocked(context):
        return
    resolved = ai_credibility.resolve_public(db, target, version)
    exact = target.content_excerpt == context.experience.raw_text
    for claim in context.payload["claims"]:
        entry = context.confirmed.get(claim["id"])
        scoped = claim["scope"]
        if claim["kind"] in {"subjective", "advice"}:
            check = context.payload["quality"]["checks"].get(str(claim["id"]), {})
            if exact and check.get("relevant") and not check.get("risk") and not check.get("embedded_fact"):
                yield target.id, {"target_id": target.id, "report_id": context.report_id, "claim_id": claim["id"],
                    "kind": claim["kind"], "course_id": target.course_id, "term": scoped["term"],
                    "assessment": "context", "stance": "context", "span": claim["span"]}
            continue
        if claim["kind"] == "fact" and exact and (
                scoped["offering"] != "unspecified" or claim["verification"]["verdict"] == "possible_conflict"):
            yield target.id, {"target_id": target.id, "report_id": context.report_id, "claim_id": claim["id"],
                "kind": "fact", "course_id": target.course_id, "term": scoped["term"],
                "assessment": "scope_unresolved", "stance": "context", "span": claim["span"]}
            continue
        if not resolved or resolved["state"] != "current" or not entry or not entry.inputs["material"]:
            continue
        term = scoped["term"]
        if not term or scoped["offering"] != "unspecified":
            continue
        conflict = entry.inputs["outcome"] == "conflict"
        common = {"target_id": target.id, "report_id": context.report_id, "claim_id": claim["id"],
                  "kind": "fact", "course_id": target.course_id, "term": term,
                  "assessment": "conflict" if conflict else "validated"}
        # Offsets on the submission are usable only when the published source is the same text.
        if exact:
            yield target.id, common | {"span": claim["span"], "stance": "claim"}
        for judgment in claim["verification"]["judgments"]:
            sid, stance = judgment["source_id"], judgment["stance"]
            selected = (stance == "supports" and sid in entry.inputs["support_ids"]
                        or conflict and stance == "contradicts" and sid in entry.inputs["opposition_ids"])
            if selected and judgment["span"] and judgment["bucket"] == "same_term":
                yield sid, common | {"span": judgment["span"], "stance": stance}


def associations(db, eligible, question, term, historical, run):
    if not eligible or not run:
        return {}
    by_id = {source.id: source for source, _ in eligible}
    hits = {}
    for target in by_id.values():
        for sid, binding in _bindings(db, target, run.version):
            source = by_id.get(sid)
            if source is None or (term and binding["term"] and canonical_term(term) != binding["term"]):
                continue
            start, end = binding["span"]
            quote = source.content_excerpt[start:end]
            if not 0 <= start < end <= len(source.content_excerpt) or not quote or privacy_warnings(quote):
                continue
            match = _best_passage(question, quote, [source.course_name, source.school, source.term], historical)
            if match and (sid not in hits or match[1] > hits[sid]["lexical"]):
                hits[sid] = binding | {"quote": quote, "lexical": match[1]}
    return hits


def prepare(item, source, claim, lexical, question, term):
    quote = item["answer_excerpt"]
    start = source.content_excerpt.find(quote) if claim is None else claim["span"][0]
    if not quote or start < 0 or (claim is None and source.content_excerpt.find(quote, start + 1) >= 0):
        item["_qa_reject"] = True
        return
    item["_qa_version"] = ai_review._source_version(source)
    item["_qa_span"] = [start, start + len(quote)]
    item["_qa_lexical"] = lexical
    if claim:
        item["_qa_claim"] = {key: value for key, value in claim.items() if key not in {"quote", "lexical"}}
        label = {"fact": "已核查事实主张", "subjective": "个人学习体验", "advice": "学习建议"}[claim["kind"]]
        if claim["assessment"] == "scope_unresolved":
            label = "授课范围待确认，可能存在分歧"
            item["citation_use"] = "supplement"
        item["scope_note"] = "；".join(filter(None, (item["scope_note"], label)))
        if claim["assessment"] == "conflict":
            item["unresolved_conflict"] = True
            item["comparison_scope"] = (claim["course_id"], claim["term"], claim["report_id"], claim["claim_id"])
    _, question_kind = classify(question)
    _, passage_kind = classify(quote)
    kind = claim["kind"] if claim else passage_kind
    if (kind in {"subjective", "advice"} and question_kind == "fact"
            or kind == "fact" and (not term or canonical_term(term) != canonical_term(source.term))
            or claim and claim["assessment"] == "context" and claim["term"] and term
            and canonical_term(term) != claim["term"]):
        item["citation_use"] = "supplement"
        item["scope_note"] = "；".join(filter(None, (item["scope_note"], "仅作背景，不能确认所问事实或适用学期")))


async def _semantic(question, items, current_ids):
    host = urlsplit(settings.embedding_endpoint).hostname
    if settings.embedding_provider != "ollama" or host not in {"localhost", "127.0.0.1", "::1"}:
        return {}
    if not items or not _embeddings.acquire(blocking=False):
        return {}
    try:
        timeout = min(settings.embedding_timeout_seconds, EMBED_DEADLINE)
        async with asyncio.timeout(timeout), httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            adapter = OllamaEmbeddings(client, settings.embedding_endpoint, settings.embedding_model,
                                       settings.embedding_dimensions, passage_cache=_cache)
            job = adapter.for_job()
            result = {}
            for start in range(0, len(items), 7):
                batch = items[start:start + 7]
                allowed = current_ids([item["id"] for item in batch])
                batch = [item for item in batch if item["id"] in allowed]
                if not batch:
                    continue
                scores = await job(question, [ClaimPassage(item["id"], item["_qa_version"], "qa",
                    item["answer_excerpt"], *item["_qa_span"], item["term"], tuple(item["_qa_span"]),
                    False, item["_qa_lexical"]) for item in batch])
                if not scores:
                    return {}
                result.update(scores)
            return result
    except (TimeoutError, ValueError):
        return {}
    finally:
        _embeddings.release()


def _rank(item):
    return -item["relevance"], -(item["score"] or 0), item["id"]


async def order(question, items, current_ids, limit):
    items = sorted((item for item in items if not item.get("_qa_reject")), key=_rank)
    current = current_ids([item["id"] for item in items])
    items = [item for item in items if item["id"] in current]
    scores = await _semantic(question, [item for item in items if "_qa_span" in item][:RERANK_LIMIT], current_ids)
    current = current_ids([item["id"] for item in items])
    items = [item for item in items if item["id"] in current]
    for item in items:
        if item["id"] in scores:
            item["relevance"] = round(0.75 * item["_qa_lexical"] + 0.25 * scores[item["id"]], 3)
    items.sort(key=_rank)
    primary = [item for item in items if item["citation_use"] == "primary"]
    supplemental = [item for item in items if item["citation_use"] == "supplement"]
    conflict = next((item for item in items if item.get("_qa_claim", {}).get("stance") == "contradicts"), None)
    if conflict:
        binding = conflict["_qa_claim"]
        side = next((item for item in items if item.get("_qa_claim", {}).get("stance") in {"claim", "supports"}
                     and all(item["_qa_claim"][key] == binding[key] for key in ("report_id", "claim_id"))), None)
        for item in (conflict, side):
            if item:
                group = primary if item["citation_use"] == "primary" else supplemental
                group.remove(item)
                group.insert(0, item)
    supplements = supplemental[:min(2, limit)]
    return primary[:max(0, limit - len(supplements))] + supplements


def still_current(db, item, version):
    if "_attachment_citation" in item:
        from .attachment_publication import citation_current
        return citation_current(db, item["id"], item["_attachment_citation"], item["answer_excerpt"])
    if "_qa_span" not in item:
        return True
    source = db.get(SourceRecord, item["id"])
    if source is None or not source.demo_data or ai_review._source_version(source) != item["_qa_version"]:
        return False
    start, end = item["_qa_span"]
    if source.content_excerpt[start:end] != item["answer_excerpt"]:
        return False
    claim = item.get("_qa_claim")
    if not claim:
        return True
    return _binding_current(db, source.id, claim, version)


def _binding_current(db, source_id, claim, version):
    if not isinstance(claim, dict) or type(claim.get("target_id")) is not int:
        return False
    target = db.scalar(select(SourceRecord).where(SourceRecord.id == claim["target_id"], *ai_evidence_filters()))
    return bool(target and (source_id, claim) in _bindings(db, target, version))


def snapshot(item):
    result = {"fi2": True, "source_excerpt_span": dict(zip(("start", "end"), item["_qa_span"], strict=True))}
    claim = item.get("_qa_claim")
    if claim and claim["assessment"] != "scope_unresolved":
        result["validated_claim"] = claim
    return result


def historical_quote_current(db, link):
    saved = link.citation_snapshot or {}
    if "attachment" in saved:
        from .attachment_publication import citation_current
        return (saved.get("source_version") == ai_review._source_version(link.source)
                and citation_current(db, link.source_id, saved["attachment"], link.claim))
    if not saved.get("fi2"):
        return True
    span = saved.get("source_excerpt_span")
    if not isinstance(span, dict):
        return False
    start, end = span.get("start"), span.get("end")
    return (type(start) is int and type(end) is int and 0 <= start < end <= len(link.source.content_excerpt)
            and saved.get("source_version") == ai_review._source_version(link.source)
            and link.source.content_excerpt[start:end] == link.claim
            and ("validated_claim" not in saved
                 or _binding_current(db, link.source_id, saved["validated_claim"], link.rule_version)))
