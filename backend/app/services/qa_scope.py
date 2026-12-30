import re

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Course
from .qa_matching import contains, course_aliases, normalize

TERM_MENTION = re.compile(r"(?<![0-9])(20[0-9]{2})\s*(?:年\s*)?([春夏秋冬])(?:季|学期)?")
HISTORICAL_APPLICABILITY = re.compile(r"还适用|仍(?:然)?适用|能否沿用|还能(?:用|参考)|(?:现在|目前).{0,10}(?:适用|有效)")
SCORING_QUESTION = re.compile(
    r"(?:一条|单条|单一|一个).{0,16}(?:最可信|最高标签)|(?:为什么|为何).{0,12}(?:不标|没有).{0,8}最可信"
    r"|(?:什么情况|哪些条件|何时|怎样|如何).{0,15}(?:标记|获得|评为|标注).{0,5}最可信参考"
)
_EVIDENCE_TOPIC = re.compile(r"(?:如何|怎么|怎样).{0,20}(?:复习|练习|整理)")


def interface_information(question: str) -> tuple[str, str] | None:
    if re.search(r"(?:已审核|已发布).{0,12}(?:课程)?经验.{0,10}(?:原文|详情)", question):
        return ("在「浏览与检索」选择课程及学期，找到已发布的经验后点击「查看详情」。"
                "详情显示稳定的来源编号及当前获准公开的原文或摘要。", "search")
    if re.search(r"(?<![A-Z0-9])M1(?![A-Z0-9]).{0,14}(?:分数|可信度|评分).{0,8}(?:如何|怎么|计算|得出)", question, re.I):
        return ("M1 是合成演示资料。按 V1.0 默认权重和固定评分日 2026-10-14，"
                "C = 0.40 × 80 + 0.25 × 100 + 0.20 × 100 + 0.15 × 70 = 87.5。"
                "当前版本和实时结果请查看可信度评分表。", "scoring")
    if re.search(r"转载.{0,14}(?:独立|数量|计分|证据|佐证)|(?:网页|来源).{0,12}(?:同样|相同).{0,14}(?:证据|独立)", question):
        text = "同源转载归并到原始来源，不增加独立佐证数，也不单独计分。只有核实为不同出处的资料才计作独立来源。"
        if re.search(r"(?<![A-Z0-9])M3(?![A-Z0-9])", question, re.I):
            text += "在合成演示样例中，M3 是 M2 的转载。"
        return text, "scoring"
    if SCORING_QUESTION.search(question) and not _EVIDENCE_TOPIC.search(question):
        return ("同组至少需要两个已核实的独立来源，才可能标注“最可信参考”。榜首至少达到 60 分，"
                "须具备日期、出处和来源类型，且没有未解决的实质性冲突。"
                "仅有一条独立来源时样本有限，单条主观经验的可信度等级最高为中等。", "scoring")
    return None


def resolve_scope(db: Session, question: str, course_id: int | None, term: str | None) -> tuple[int | None, str | None]:
    selected = db.get(Course, course_id) if course_id is not None else None
    if course_id is not None and (selected is None or not selected.active):
        raise HTTPException(404, "课程不存在或未启用")

    catalog = db.execute(select(Course.id, Course.name, Course.school, Course.active, Course.code)).all()
    folded = normalize(question)
    # Exact catalog names take priority over short aliases, but aliases and
    # stable course codes also resolve when the user types only a keyword.
    mentions = [course for course in catalog if course.name and contains(folded, course.name)]
    if not mentions:
        mentions = [course for course in catalog if (course.name and
                    any(contains(folded, alias) for alias in course_aliases(course.name))) or
                    (course.code and contains(folded, course.code))]
    # Prefer an explicitly named longer course over a short name contained within it.
    mentions = [course for course in mentions if not any(course.name.casefold() != other.name.casefold()
                and course.name.casefold() in other.name.casefold() for other in mentions)]
    if selected is not None:
        different_course = any(course.name.casefold() != selected.name.casefold() for course in mentions)
        different_school = any(course.school != selected.school and course.school and normalize(course.school) in folded
                               for course in mentions)
        if different_course or different_school:
            raise HTTPException(422, "提问与已选课程或学校不一致，请先核对课程及学校。")
    else:
        active = [course for course in mentions if course.active]
        named_schools = [course for course in mentions if course.school and normalize(course.school) in folded]
        if named_schools:
            active = [course for course in named_schools if course.active]
        if len(active) > 1:
            raise HTTPException(422, "问题匹配多门课程，请先选择课程及学校")
        if active:
            course_id = active[0].id
        elif mentions:
            raise HTTPException(404, "问题所指的课程已停用")

    term = (term or "").strip() or None
    explicit = TERM_MENTION.fullmatch(term) if term else None
    if explicit:
        term = "".join(explicit.groups())
    mentioned = {"".join(match.groups()) for match in TERM_MENTION.finditer(question)}
    if len(mentioned) > 1 or (term and mentioned and term not in mentioned):
        raise HTTPException(422, "提问与学期选择不一致或涉及多个学期，请核对后选择一个学期。")
    return course_id, term or next(iter(mentioned), None)
