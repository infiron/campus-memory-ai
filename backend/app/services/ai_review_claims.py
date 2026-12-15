"""Extract bounded verbatim claims and assign scope from trusted submission metadata."""

from dataclasses import dataclass
import re

from .ai_review_schema import ClaimCategory, ClaimKind, ClaimOutput
from .claim_review import comparison_text

MAX_CLAIMS = 12
EXTRACTOR_VERSION = "local-claim-mock-v1"
_TERM = re.compile(r"(?<!\d)(20\d{2})\s*年?\s*([春夏秋冬])(?:季)?(?:学期)?(?![节游晚])")
_LEGACY_TERM = re.compile(r"(?:大[一二三四][上下]|第[一二12]学期|[上下]学期|(?:上|下|这|本|今|去|往)学期)")
_OFFERING = re.compile(r"我们班|本班|这个班|教学班|班组|第[一二三四五\d]+班|这位老师|本组|我们组")
_DEPENDENT = re.compile(r"^(?:其中|且|并且|除|选做|可选|仅限|只限|但仅|但不包括|以.+为准)")
_PREFIX = re.compile(r"^(?:20\d{2}(?:年)?[春夏秋冬](?:季)?(?:学期)?|我们班|本班|本学期|在我们班)$")
_ADVICE = re.compile(r"建议|不妨|可以先|推荐|宜先|复习时可以|最好|可以.*(?:复习|笔记|错题)")
_DIFFICULTY = re.compile(r"很难|较难|最难|难点|不懂|吃力|跟不上|难理解|困难|有点难")
_HEDGE = re.compile(r"听说|据说|可能|似乎|大概|不确定|我猜|是不是|我记不清|尚未确定|计划|拟采用")


@dataclass(frozen=True)
class Clause:
    start: int
    end: int
    context_start: int
    context_end: int


def canonical_term(term: str) -> str | None:
    match = _TERM.fullmatch(comparison_text(term))
    return "".join(match.groups()) if match else None


def scope_term_hints(context: str) -> tuple[list[str], bool, bool]:
    normalized = comparison_text(context)
    explicit = sorted({"".join(match.groups()) for match in _TERM.finditer(normalized)})
    return explicit, bool(_LEGACY_TERM.search(normalized)), bool(_OFFERING.search(context))


def term_order(term: str) -> tuple[int, int]:
    return int(term[:4]), "春夏秋冬".index(term[-1])


def clauses(text: str) -> list[Clause]:
    result = []
    for sentence in re.finditer(r"[^。！？!?；;\n]+", text):
        sentence_text = sentence.group()
        chunks = []
        start = 0
        for delimiter in re.finditer(r"，|(?<!\d),|,(?!\d)", sentence_text):
            chunks.append((start, delimiter.start()))
            start = delimiter.end()
        chunks.append((start, len(sentence_text)))
        spans = []
        prefix = None
        for left, right in chunks:
            raw = sentence_text[left:right]
            item = raw.strip()
            if not item:
                continue
            left += len(raw) - len(raw.lstrip())
            right = left + len(item)
            if _PREFIX.fullmatch(comparison_text(item)):
                prefix = left
                continue
            if spans and _DEPENDENT.match(item):
                spans[-1] = (spans[-1][0], right)
            else:
                spans.append((prefix if prefix is not None else left, right))
            prefix = None
        for left, right in spans:
            for start, end in _split_facts(sentence_text, left, right):
                result.append(Clause(sentence.start() + start, sentence.start() + end,
                                     sentence.start(), sentence.end()))
    return result


def _split_facts(text: str, left: int, right: int) -> list[tuple[int, int]]:
    # Split a conjunction only if it connects two distinct factual categories.
    raw = text[left:right]
    for joiner in re.finditer(r"并且|同时|以及|且", raw):
        before = raw[:joiner.start()].rstrip()
        after = raw[joiner.end():].lstrip()
        first, first_kind = classify(before)
        second, second_kind = classify(after)
        if first_kind == second_kind == "fact" and first != second:
            return [(left, left + len(before)), (right - len(after), right)]
    return [(left, right)]


def classify(text: str) -> tuple[ClaimCategory, ClaimKind]:
    if _ADVICE.search(text):
        return "study_advice", "advice"
    if _DIFFICULTY.search(text):
        return "learning_difficulty", "subjective"
    kind: ClaimKind = "uncertain" if _HEDGE.search(text) else "fact"
    if re.search(r"占比|权重|成绩比例|(?:占|期末|平时|期中|成绩|考试|作业).{0,12}(?:\d+(?:\.\d+)?[%％]|百分之[一二两三四五六七八九十百零〇\d]+)", text):
        return "grade_weight", kind
    if re.search(r"闭卷|开卷|考核方式|考试形式|随堂测验|笔试|口试|项目考核|期末考试|期中考试", text):
        return "assessment_method", kind
    if re.search(r"实验|上机|实操", text):
        return "lab_requirement", kind
    if re.search(r"作业|提交|每周.*练习|练习题", text):
        return "assignment_requirement", kind
    if re.search(r"教学内容|讲授|课程.*涵盖|课堂.*讲|教材.*第|学习了", text):
        return "teaching_content", kind
    return "other", "uncertain"


def usable_clause(text: str) -> bool:
    return 2 <= len(text) <= 300 and (len(text) >= 4 or classify(text)[0] != "other")


async def mock_claim_provider(text: str) -> object:
    claims = []
    for clause in [item for item in clauses(text) if usable_clause(text[item.start:item.end])][:MAX_CLAIMS]:
        quote = text[clause.start:clause.end]
        category, kind = classify(quote)
        claims.append({"start": clause.start, "end": clause.end, "quote": quote,
                       "category": category, "kind": kind})
    return {"claims": claims}


def validate_claims(output: object, text: str, *, school: str, course_id: int, submission_term: str) -> dict:
    parsed = ClaimOutput.model_validate(output)
    all_clauses = clauses(text)
    available = [clause for clause in all_clauses if usable_clause(text[clause.start:clause.end])]
    allowed = {(clause.start, clause.end): clause for clause in available}
    claims = []
    seen = set()
    for proposed in sorted(parsed.claims, key=lambda claim: claim.start):
        span = (proposed.start, proposed.end)
        clause = allowed.get(span)
        if clause is None or span in seen or text[slice(*span)] != proposed.quote:
            raise ValueError("invalid claim span")
        if (proposed.category, proposed.kind) != classify(proposed.quote):
            raise ValueError("invalid claim classification")
        seen.add(span)
        context_span = [clause.context_start, clause.context_end]
        context = text[slice(*context_span)]
        scope = _scope(context, proposed.quote, proposed.kind, submission_term)
        claims.append({"id": len(claims) + 1, "category": proposed.category, "kind": proposed.kind,
                       "span": list(span), "context_span": context_span, "scope": scope})
    return {"schema_version": 1, "extractor_version": EXTRACTOR_VERSION, "school": school,
            "course_id": course_id, "truncated": len(all_clauses) > len(available) or len(available) > MAX_CLAIMS,
            "claims": claims}


def _scope(context: str, quote: str, kind: ClaimKind, submission_term: str) -> dict:
    explicit, legacy_term, offering_restricted = scope_term_hints(context)
    term = canonical_term(submission_term)
    offering = "restriction_unverified" if offering_restricted else "unspecified"
    result = {"type": "unresolved", "term": term, "reported_terms": explicit, "offering": offering}
    if len(explicit) > 1 or (term and explicit and explicit[0] != term):
        return result | {"reason": "term_mismatch"}
    if kind in {"subjective", "uncertain"}:
        return result | {"type": "personal" if kind == "subjective" else "unresolved",
                         "reason": "subjective" if kind == "subjective" else "unclassified"}
    restricted_advice = explicit or legacy_term or offering_restricted or re.search(
        r"闭卷|开卷|本次考试|本学期|考试范围|期末占|成绩占", quote
    )
    if kind == "advice" and not restricted_advice:
        return result | {"type": "general_advice", "term": None, "reason": None}
    if not term or legacy_term:
        return result | {"reason": "term_unverified"}
    return result | {"type": "term_specific", "reason": None}
