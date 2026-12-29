"""Build lexical evidence groups for individual AI-2 claims."""

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from math import isfinite

from ..models import SourceRecord
from .ai_review_claims import canonical_term, classify, clauses, scope_term_hints, term_order, usable_clause
from .claim_review import source_scope
from .input_policy import privacy_warnings
from .retrieval import tokenize

RESULTS_PER_GROUP = 3
SHORTLIST_PER_GROUP = 6
MAX_EXCERPT = 3000

Embedder = Callable[[str, list[tuple[int, str]]], Awaitable[dict[int, float]]]


@dataclass(frozen=True)
class ClaimPassage:
    source_id: int
    version: str
    scope: str
    passage: str
    start: int
    end: int
    term: str | None
    context_span: tuple[int, int]
    offering_restricted: bool
    lexical: float

    def reference(self) -> dict:
        return {"source_id": self.source_id, "bucket": self.scope,
                "span": [self.start, self.end], "term": self.term, "context_span": list(self.context_span),
                "offering_restricted": self.offering_restricted}


ClaimGroups = dict[int, dict[str, list[ClaimPassage]]]


def _bucket(claim: dict, source_term: str | None, general_advice: bool, passage_kind: str,
            include_later_history: bool) -> str | None:
    scope = claim["scope"]
    if include_later_history and claim["kind"] == "subjective":
        if passage_kind == "subjective" and source_term == scope["term"]:
            return "same_term"
        return None
    if claim["kind"] == "advice":
        if passage_kind != "advice":
            return None
        if general_advice and scope["type"] == "general_advice":
            return "general_advice"
        if scope["type"] == "term_specific" and source_term == scope["term"]:
            return "same_term"
        return None
    if scope["type"] != "term_specific" or general_advice or passage_kind != "fact":
        return None
    if not source_term:
        return "term_unverified"
    if source_term == scope["term"]:
        return "same_term"
    if include_later_history or term_order(source_term) < term_order(scope["term"]):
        return "historical"
    return None


def shortlist(
    text: str, claims: list[dict], sources: Iterable[SourceRecord],
    version_of: Callable[[SourceRecord], str | None], *, include_later_history: bool = False,
) -> ClaimGroups:
    queries = [(claim, tokenize(text[slice(*claim["span"])])) for claim in claims
               if claim["scope"]["type"] in {"term_specific", "general_advice"}]
    result: ClaimGroups = {claim["id"]: {} for claim, _ in queries}
    if not queries:
        return result
    for source in sources:
        value = source.content_excerpt
        if privacy_warnings(value) or privacy_warnings(source.term):
            continue
        version = version_of(source)
        if not version:
            continue
        term = canonical_term(source.term)
        reviewed = source_scope(source)
        advice = bool(reviewed and reviewed[1] == "general_advice"
                      and (source.claim_review or {}).get("basis"))
        # Scan original clauses and preserve qualifiers. Skip an incomplete trailing clause at the scan boundary.
        excerpt = value[:MAX_EXCERPT]
        for clause in clauses(excerpt):
            if clause.context_end == len(excerpt) and len(value) > MAX_EXCERPT:
                continue
            passage = excerpt[clause.start:clause.end]
            if not usable_clause(passage):
                continue
            category, kind = classify(passage)
            scope_context = excerpt[clause.context_start:clause.context_end]
            explicit, ambiguous_term, offering_restricted = scope_term_hints(scope_context)
            term_consistent = not ambiguous_term and (not explicit or explicit == [term])
            eligible_term = term if term_consistent else None
            words = tokenize(passage)
            for claim, query in queries:
                if category != claim["category"] or not query:
                    continue
                if (not include_later_history and term and claim["kind"] == "fact"
                        and term_order(term) > term_order(claim["scope"]["term"])):
                    continue
                bucket = _bucket(claim, eligible_term, advice and not offering_restricted, kind, include_later_history)
                overlap = query & words
                if bucket is None or not overlap:
                    continue
                candidate = ClaimPassage(source.id, version, bucket, passage, clause.start, clause.end,
                                         eligible_term, (clause.context_start, clause.context_end),
                                         offering_restricted, len(overlap) / len(query))
                group = result[claim["id"]].setdefault(bucket, [])
                prior = next((item for item in group if item.source_id == source.id), None)
                if prior and prior.lexical >= candidate.lexical:
                    continue
                if prior:
                    group.remove(prior)
                group.append(candidate)
                group.sort(key=lambda item: (-item.lexical, item.source_id, item.start))
                del group[SHORTLIST_PER_GROUP:]
    return result


ClaimEmbedder = Callable[[str, list[ClaimPassage]], Awaitable[dict[int, float]]]


def adapt_embedder(embedder: Embedder) -> ClaimEmbedder:
    async def embed(query: str, candidates: list[ClaimPassage]) -> dict[int, float]:
        return await embedder(query, [(item.source_id, item.passage) for item in candidates])
    return embed


async def rerank(query: str, candidates: list[ClaimPassage], embedder: ClaimEmbedder) -> tuple[list[ClaimPassage], bool]:
    try:
        scores = await embedder(query, candidates)
    except Exception:
        return candidates, False
    expected = {item.source_id for item in candidates}
    if (not isinstance(scores, dict) or set(scores) != expected
            or any(type(value) not in (float, int) or not isfinite(value) or not 0 <= value <= 1
                   for value in scores.values())):
        return candidates, False
    return sorted(candidates, key=lambda item: (
        -(0.75 * item.lexical + 0.25 * scores[item.source_id]), item.source_id, item.start,
    )), True
