import asyncio
from dataclasses import replace

import httpx
import pytest
from sqlalchemy import select

from app.models import AIReviewJob, Course, Experience, SourceRecord, User
from app.services import ai_review
from app.services.ai_review_verification import assess
from app.services.permission_records import SourceAuthorization, record_permission_basis
from test_ai2_claims import add_source, structured
from test_ai_review import confirm, draft, get_review, make_due, pilot


@pytest.fixture
def verifying(structured, monkeypatch):
    monkeypatch.setattr(ai_review, "settings", replace(ai_review.settings, ai_review_verify_glm=True))
    return structured


def enqueue(pilot, text, passages):
    _, sessions, _ = pilot
    exp_id = draft(pilot, text)
    assert confirm(pilot, exp_id).json()["experience"]["ai_review_revision"] == 1
    sources = []
    with sessions.begin() as db:
        exp = db.get(Experience, exp_id)
        for i, (passage, kwargs) in enumerate(passages):
            sources.append(add_source(db, exp, f"ai3-{exp_id}-{i}", passage, **kwargs))
    return exp_id, sources


async def compare(request):
    return {"judgments": [
        {"passage_id": row["passage_id"], "stance": "contradicts" if "开卷" in row["text"] else "supports",
         "quote": row["text"]}
        for claim in request["claims"] for row in claim["passages"]
    ]}


def claims_of(pilot, exp_id):
    return get_review(pilot, exp_id).json()["report"]["claim_review"]["claims"]


@pytest.mark.parametrize("exam,passages,expected,historical", [
    ("期末考试采用闭卷笔试", [("期末考试采用开卷笔试", {})], "contradicted", False),
    ("期末考试采用闭卷笔试", [("期末考试采用闭卷笔试", {}), ("期末考试采用开卷笔试", {})], "conflict", False),
    ("本班期末考试采用闭卷笔试", [("另一教学班期末考试采用开卷笔试", {})], "possible_conflict", False),
    ("期末考试采用闭卷笔试", [("期末考试采用开卷笔试", {"term": "2025秋"}), ("期末考试采用闭卷笔试", {})],
     "single_source_support", True),
    ("期末考试采用闭卷笔试", [("期末考试采用开卷笔试", {"term": "未知"})], "insufficient", False),
    ("期末考试采用闭卷笔试", [], "insufficient", False),
])
def test_scope_and_evidence_control_verdict(verifying, exam, passages, expected, historical):
    exp_id, _ = enqueue(verifying, exam, passages)
    assert asyncio.run(ai_review.process_one(verifier=compare))
    verdict = claims_of(verifying, exp_id)[0]["verification"]
    assert (verdict["verdict"], verdict["historical_difference"]) == (expected, historical)
    assert "report" not in get_review(verifying, exp_id, "contributor").json()


def test_only_reviewed_independent_origins_count():
    course = Course(id=1, name="合成课程", school="合成学校", active=True)
    first = SourceRecord(course=course, school=course.school, course_name=course.name, id=1, url="https://example.test/1", status="active", course_id=1, term="2026春",
                         permission="full_text_allowed", source_code="1", title="合成", claim_group="期末考试",
                         link_status="verified", content_excerpt="期末采用闭卷考核",
                         claim_review={"scope": "term_specific", "origin": "independent"})
    second = SourceRecord(course=course, school=course.school, course_name=course.name, id=2, url="https://example.test/2", status="active", course_id=1, term="2026春",
                          permission="full_text_allowed", source_code="2", title="合成", claim_group="期末考试",
                          link_status="verified", content_excerpt="期末考核为闭卷笔试",
                          claim_review={"scope": "term_specific", "origin": "independent"})
    claim = {"id": 1, "scope": {"offering": "unspecified"}, "retrieval_status": "candidates_found"}
    rows = [{"source_id": row.id, "bucket": "same_term", "stance": "supports", "offering_restricted": False}
            for row in (first, second)]
    assess([claim], {1: rows}, [], {1: first, 2: second})
    assert claim["verification"]["verdict"] == "independent_support"
    second.content_excerpt = first.content_excerpt
    assess([claim], {1: rows}, [], {1: first, 2: second})
    assert (claim["verification"]["verdict"], claim["verification"]["independent_origins"]) == ("source_support", 1)


@pytest.mark.parametrize("failure", ["quote", "unknown_id", "missing", "duplicate", "timeout", "429"])
def test_retries_and_exhaustion_keep_authorized_candidates(verifying, failure):
    _, sessions, _ = verifying
    exp_id, _ = enqueue(verifying, "期末考试采用闭卷笔试", [("期末考试采用闭卷笔试", {})])

    async def fail(request):
        output = await compare(request)
        if failure == "quote":
            output["judgments"][0]["quote"] = "期末取消考试"
        elif failure == "unknown_id":
            output["judgments"][0]["passage_id"] = "p999"
        elif failure == "missing":
            output["judgments"].clear()
        elif failure == "duplicate":
            output["judgments"].append(output["judgments"][0])
        elif failure == "timeout":
            raise TimeoutError
        else:
            req = httpx.Request("POST", "https://example.test")
            raise httpx.HTTPStatusError("rate limited", request=req,
                                        response=httpx.Response(429, headers={"Retry-After": "17"}))
        return output

    for idx in range(ai_review.MAX_ATTEMPTS):
        assert asyncio.run(ai_review.process_one(verifier=fail))
        result = get_review(verifying, exp_id).json()
        if idx < ai_review.MAX_ATTEMPTS - 1:
            assert result["state"] == "queued"
            if failure == "429":
                with sessions() as db:
                    job = db.scalar(select(AIReviewJob))
                    assert job.available_at > job.created_at
            make_due(sessions, exp_id)
    assert result["state"] == "completed" and result["reason"] == "verification_unavailable"
    review = result["report"]["claim_review"]
    assert review["verification"]["state"] == "unavailable"
    assert review["claims"][0]["evidence"] and "verification" not in review["claims"][0]


@pytest.mark.parametrize("when", ["during", "after"])
def test_permission_proof_required_and_revocation_masks(verifying, when):
    _, sessions, _ = verifying
    exp_id, ids = enqueue(verifying, "期末考试采用闭卷笔试", [
        ("期末考试采用闭卷笔试", {"permission": "abstract_allowed", "link_status": "verified", "url": "https://example.test/allowed"}),
        ("期末考试采用开卷笔试", {"permission": "abstract_allowed", "link_status": "verified", "url": "https://example.test/no-proof"}),
    ])
    with sessions.begin() as db:
        admin = db.scalar(select(User).where(User.username == "admin_demo"))
        record_permission_basis(db, db.get(SourceRecord, ids[0]), SourceAuthorization(
            permission_grantor="合成授权方", permission_usage="合成核验", permission_reference="synthetic-proof",
        ), admin, "abstract_allowed")

    def revoke():
        with sessions.begin() as db:
            db.get(SourceRecord, ids[0]).permission = "link_only"

    async def provider(request):
        assert [row["text"] for claim in request["claims"] for row in claim["passages"]] == ["期末考试采用闭卷笔试"]
        if when == "during":
            revoke()
        return await compare(request)

    assert asyncio.run(ai_review.process_one(verifier=provider))
    if when == "after":
        assert claims_of(verifying, exp_id)[0]["verification"]["verdict"] == "single_source_support"
        revoke()
    result = get_review(verifying, exp_id).json()
    assert result["reason"] == "evidence_changed" and "report" not in result


def test_worker_can_finish_previous_job_under_its_original_policy(verifying, monkeypatch):
    with monkeypatch.context() as old:
        old.setattr(ai_review, "settings", replace(ai_review.settings, ai_review_verify_glm=False))
        prior, _ = enqueue(verifying, "期末考试采用闭卷笔试", [])
    current, _ = enqueue(verifying, "期末考试采用开卷笔试", [])
    assert asyncio.run(ai_review.process_one(verifier=compare))
    assert asyncio.run(ai_review.process_one(verifier=compare))
    assert "verification" not in get_review(verifying, prior).json()["report"]["claim_review"]
    assert get_review(verifying, current).json()["policy_version"] == "shadow-v3"
