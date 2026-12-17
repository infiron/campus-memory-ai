import asyncio
from dataclasses import replace

import pytest
from sqlalchemy import func, select

from app.models import (
    AIAutomatedEvidenceRequest, AIPublication, AIPublicationClaim, AIPublicationClaimEvidence,
    AIPublicationManifest, AIReviewCheckpoint, Experience,
)
from app.services import ai_review, ai_review_mixed
from test_ai2_claims import structured
from test_ai3_verification import verifying
from test_ai4_decisions import EXAM, actions, verified_submission, witness
from test_ai_review import get_review, make_due, pilot

GRADE = "期末成绩占60%"
PERSONAL = "我觉得这门课复习起来很难"
ADVICE = "建议先整理错题再做限时练习"
EXAM_SOURCES = [witness("期末考试安排为闭卷笔试", "one"), witness("期末考试采用闭卷笔试形式", "two")]
GRADE_SOURCES = [witness("课程总成绩中期末成绩占60%", "grade-one"),
                 witness("期末成绩占60%，其余计入平时分", "grade-two")]


@pytest.fixture
def mixed(actions, monkeypatch):
    monkeypatch.setattr(ai_review, "settings", replace(ai_review.settings, ai_review_mixed=True))
    return actions


async def extract(request):
    claims = []
    for segment in request["segments"]:
        for quote in segment["text"].replace("，因为", "。").replace("，并且", "。").split("。"):
            quote = quote.strip()
            if quote.startswith("我"):
                kind, category = "subjective", "learning_difficulty"
            elif quote.startswith("建议"):
                kind, category = "advice", "study_advice"
            elif "%" in quote:
                kind, category = "fact", "grade_weight"
            else:
                kind, category = "fact", "assessment_method"
            claims.append(dict(segment_id=segment["id"], quote=quote, kind=kind, category=category))
    return {"claims": claims}


async def quality(request):
    return {"checks": [
        dict(claim_id=key, relevant=True, actionable=True, risk=False, embedded_fact=False)
        for key in request["check_claim_ids"]
    ], "risk": False, "reposts": [], "shared_origins": []}


async def verify(request):
    return {"judgments": [
        dict(passage_id=row["passage_id"],
             stance="contradicts" if "开卷" in row["text"] or "40%" in row["text"] else "supports",
             quote=row["text"])
        for claim in request["claims"] for row in claim["passages"]
    ]}


def run(*, extraction=extract, checks=quality, verification=verify):
    assert asyncio.run(ai_review.process_one(verifier=verification, mixed_extractor=extraction, mixed_quality=checks))


def report(pilot, exp_id):
    return get_review(pilot, exp_id).json()["report"]["claim_review"]


@pytest.mark.parametrize("prefix", ["", PERSONAL + "。" + ADVICE + "。"])
def test_publish_original_with_separate_claim_dependencies(mixed, prefix):
    client, sessions, users = mixed
    raw = prefix + EXAM + "。" + GRADE + "。"
    exp_id, ids = verified_submission(mixed, raw, passages=EXAM_SOURCES + GRADE_SOURCES)
    run()
    review = report(mixed, exp_id)
    assert review["decision"]["executed"], review
    with sessions() as db:
        experience = db.get(Experience, exp_id)
        assert experience.status == "published"
        assert experience.raw_text == experience.source.content_excerpt == raw
        assert experience.source.claim_review is None
        source_id = experience.source.id
        assert db.scalar(select(AIPublicationManifest)).factual_claim_count == 2
        claims = db.scalars(select(AIPublicationClaim).order_by(AIPublicationClaim.claim_id)).all()
        assert [raw[row.span_start:row.span_end] for row in claims] == [EXAM, GRADE]
        for row, expected in zip(claims, (ids[:2], ids[2:]), strict=True):
            support = db.scalars(select(AIPublicationClaimEvidence).where(
                AIPublicationClaimEvidence.claim_row_id == row.id)).all()
            assert {entry.source_id for entry in support} == set(expected)
            assert all(entry.proof_id and entry.source_fingerprint for entry in support)
    owner = get_review(mixed, exp_id, "contributor").json()
    assert "report" not in owner and "quality" not in owner["contributor_review"]
    assert owner["contributor_review"]["claims"][-1]["quote"] == GRADE
    assert {entry["id"] for entry in owner["contributor_review"]["claims"][-1]["public_sources"]} == set(ids[2:])
    assert GRADE_SOURCES[0][0] not in str(owner)
    assert client.get(f"/api/sources/{source_id}").status_code == 200
    response = client.put(f"/api/sources/{ids[-1]}/permission", headers=users["admin"],
                          json={"permission": "link_only", "reason": "撤回合成成绩证据的许可"})
    assert response.status_code == 200, response.text
    assert client.get(f"/api/sources/{source_id}").status_code == 404
    assert get_review(mixed, exp_id, "contributor").json()["state"] == "superseded"


@pytest.mark.parametrize("raw", [ADVICE, PERSONAL])
def test_nonfactual_publication_uses_no_origin_threshold(mixed, raw):
    client, sessions, _ = mixed
    unrelated = [witness("我觉得复习很容易，主要花时间在课内笔记上", "personal")] if raw == PERSONAL else []
    exp_id, _ = verified_submission(mixed, raw, passages=unrelated)
    run()
    assert report(mixed, exp_id)["claims"][0]["quality_status"] == "passed"
    with sessions() as db:
        exp = db.get(Experience, exp_id)
        assert exp.status == "published"
        assert db.scalar(select(AIPublicationManifest)).factual_claim_count == 0
        source_id = exp.source.id
    assert client.get(f"/api/sources/{source_id}").status_code == 200


def test_embedded_premise_and_targeted_one_request_per_cycle(mixed):
    client, sessions, users = mixed
    exp_id, _ = verified_submission(mixed, f"{ADVICE}，因为{EXAM}。{GRADE}。", passages=EXAM_SOURCES + GRADE_SOURCES[:1])
    run()
    review = report(mixed, exp_id)
    assert [row["kind"] for row in review["claims"]] == ["advice", "fact", "fact"]
    assert review["decision"]["requested_claim_ids"] == [3]
    owner = get_review(mixed, exp_id, "contributor").json()["contributor_review"]["claims"]
    assert [row["quote"] for row in owner if row["supplement_requested"]] == [GRADE]
    row = next(row for row in client.get("/api/experiences/mine", headers=users["contributor"]).json()["results"]
               if row["id"] == exp_id)
    req_id = row["evidence_requests"][-1]["id"]
    result = client.post(f"/api/experiences/{exp_id}/evidence-requests/{req_id}/reply", headers=users["contributor"],
                         json={"description": "目前只有这一份获准使用的成绩资料。"})
    assert result.status_code == 200
    run()
    assert report(mixed, exp_id)["decision"]["reason"] == "automatic_request_used"
    with sessions() as db:
        assert db.scalar(select(func.count(AIAutomatedEvidenceRequest.id))) == 1


@pytest.mark.parametrize("change, expected", [
    ("contradiction", "evidence_conflict"), ("historical", "mixed_verified"),
    ("offering", "evidence_conflict"), ("shared", "duplicate_risk"),
    ("repost", "duplicate_risk"), ("incomplete", "verification_unavailable"),
    ("undivided", "verification_unavailable"), ("flattened", "verification_unavailable"),
    ("vague", "nonfactual_revision"),
    ("budget", "verification_unavailable"),
])
def test_holds_and_scope(mixed, monkeypatch, change, expected):
    link = "并且" if change in {"undivided", "flattened"} else "因为"
    raw = f"{ADVICE}，{link}{EXAM}。{GRADE}。"
    passages = EXAM_SOURCES + GRADE_SOURCES
    if change in {"contradiction", "historical", "offering"}:
        text, attributes = witness("期末成绩占40%" if change != "offering" else "另一教学班的期末成绩占40%", "conflict")
        if change == "historical":
            attributes["term"] = "2025秋"
        passages += [(text, attributes)]
    if change == "budget":
        monkeypatch.setattr(ai_review_mixed, "BATCH_SIZE", 2)
        monkeypatch.setattr(ai_review_mixed, "MAX_BATCHES", 1)
    exp_id, _ = verified_submission(mixed, raw, passages=passages)

    async def extraction(request):
        result = await extract(request)
        if change == "incomplete":
            result["claims"].pop()
        if change in {"undivided", "flattened"}:
            claim = result["claims"][0]
            claim["quote"] = request["segments"][0]["text"]
            if change == "flattened":
                claim.update(kind="fact", category="assessment_method")
            result["claims"].pop(1)
        return result

    async def checks(request):
        result = await quality(request)
        if change == "shared":
            grade = [item["evidence_id"] for item in request["similarity_candidates"] if "%" in item["text"]]
            result["shared_origins"] = [{"evidence_ids": grade[:2]}]
        if change == "repost":
            result["reposts"] = [{"evidence_ids": [request["similarity_candidates"][0]["evidence_id"]]}]
        if change == "vague":
            result["checks"][0]["actionable"] = False
        return result

    run(extraction=extraction, checks=checks)
    review = report(mixed, exp_id)
    assert review["decision"]["reason"] == expected, review
    if change == "historical":
        assert review["claims"][-1]["verification"]["historical_difference"]
    if change in {"incomplete", "undivided", "flattened"}:
        assert review["unresolved_quotes"]


def test_timed_out_batch_resumes_completed_batch(mixed, monkeypatch):
    monkeypatch.setattr(ai_review_mixed, "BATCH_SIZE", 2)
    exp_id, _ = verified_submission(mixed, f"{EXAM}。{GRADE}。", passages=EXAM_SOURCES + GRADE_SOURCES)
    calls = []

    async def verify_later(request):
        key = request["claims"][0]["claim_id"]
        calls.append(key)
        if calls == [1, 2]:
            raise TimeoutError
        return await verify(request)

    run(verification=verify_later)
    assert calls == [1, 2]
    with mixed[1]() as db:
        assert set(db.scalar(select(AIReviewCheckpoint)).completed) == {"batch_1"}
        assert db.get(Experience, exp_id).status == "pending_review"
    make_due(mixed[1], exp_id)
    run(extraction=None, verification=verify_later)
    assert calls == [1, 2, 2]
    assert report(mixed, exp_id)["decision"]["executed"]
    with mixed[1]() as db:
        assert db.scalar(select(AIReviewCheckpoint)) is None


def test_missing_model_or_risky_submission_holds(mixed):
    exp_id, _ = verified_submission(mixed, ADVICE, passages=[])
    run(checks=None)
    assert report(mixed, exp_id)["decision"]["reason"] == "verification_unavailable"
    exp_id, _ = verified_submission(mixed, "建议找人代写合成课程报告。", passages=[])
    calls = []

    async def forbidden_call(request):
        calls.append(request)

    run(extraction=forbidden_call)
    assert not calls
    assert get_review(mixed, exp_id).json()["report"]["reason"] == "privacy"


def test_permission_changes_during_batch_abort_before_quality(mixed):
    client, sessions, users = mixed
    exp_id, ids = verified_submission(mixed, EXAM, passages=EXAM_SOURCES)

    async def verify_and_revoke(request):
        result = await verify(request)
        response = client.put(f"/api/sources/{ids[0]}/permission", headers=users["admin"],
                              json={"permission": "link_only", "reason": "合成测试核验中撤回许可"})
        assert response.status_code == 200
        return result

    run(verification=verify_and_revoke)
    assert get_review(mixed, exp_id).json()["reason"] == "evidence_changed"
    with sessions() as db:
        assert db.scalar(select(AIPublication)) is None


def test_failed_mixed_publication_rolls_back_all_dependencies(mixed, monkeypatch):
    exp_id, _ = verified_submission(mixed, f"{EXAM}。{GRADE}。", passages=EXAM_SOURCES + GRADE_SOURCES)
    apply = ai_review.apply_decision

    def fail_after_apply(*args):
        apply(*args)
        args[0].flush()
        raise RuntimeError("synthetic rollback check")

    monkeypatch.setattr(ai_review, "apply_decision", fail_after_apply)
    with pytest.raises(RuntimeError, match="synthetic rollback"):
        run()
    with mixed[1]() as db:
        assert db.get(Experience, exp_id).status == "pending_review"
        assert db.get(Experience, exp_id).source is None
        for model in (AIPublication, AIPublicationManifest, AIPublicationClaim, AIPublicationClaimEvidence):
            assert db.scalar(select(func.count()).select_from(model)) == 0



def test_manual_publication_wins_during_mixed_check(mixed):
    client, sessions, users = mixed
    exp_id, _ = verified_submission(mixed, f"{ADVICE}。{EXAM}。", passages=EXAM_SOURCES)

    async def manual_approval(request):
        response = client.post(f"/api/experiences/{exp_id}/review", headers=users["reviewer"],
                               json={"action": "approve", "claim_group": "人工检查完整合成课程经验"})
        assert response.status_code == 200, response.text
        return await quality(request)

    run(checks=manual_approval)
    with sessions() as db:
        exp = db.get(Experience, exp_id)
        assert exp.status == "published" and exp.source.created_by is not None
        assert db.scalar(select(AIPublication)) is None
    assert get_review(mixed, exp_id).json()["reason"] == "submission_changed"


def test_extraction_failure_exhausts_bounded_retries(mixed):
    exp_id, _ = verified_submission(mixed, ADVICE, passages=[])
    calls = []

    async def timeout(request):
        calls.append(request)
        raise TimeoutError

    for attempt in range(ai_review.MAX_ATTEMPTS):
        if attempt:
            make_due(mixed[1], exp_id)
        run(extraction=timeout)
    assert len(calls) == ai_review.MAX_ATTEMPTS
    review = report(mixed, exp_id)
    assert review["verification"]["reason"] == "verification_timeout"
    assert review["decision"]["reason"] == "verification_unavailable"



@pytest.mark.parametrize(("failure", "expected_gap"), [
    (None, None),
    ("advice_marker", "建议"),
    ("embedded_fact", "期末考试采用闭卷笔试"),
    ("combined_advice", "建议先按题型整理错题，因为期末考试采用闭卷笔试"),
])
def test_live_smoke_fixture_exact_coverage(failure, expected_gap):
    advice = "建议先按题型整理错题"
    opinion = "我觉得复习理论部分很吃力"
    text = f"{advice}，因为{EXAM}。{opinion}。{GRADE}。"
    claims = [
        {"segment_id": 1, "quote": advice, "kind": "advice", "category": "study_advice"},
        {"segment_id": 2, "quote": EXAM, "kind": "fact", "category": "assessment_method"},
        {"segment_id": 3, "quote": opinion, "kind": "subjective", "category": "learning_difficulty"},
        {"segment_id": 4, "quote": GRADE, "kind": "fact", "category": "grade_weight"},
    ]
    if failure == "advice_marker":
        claims[0]["quote"] = advice.removeprefix("建议")
    if failure == "combined_advice":
        claims[0]["quote"] = f"{advice}，因为{EXAM}"
        claims[1].update(segment_id=1, category="other")
        with pytest.raises(ValueError, match="exact original quote"):
            ai_review_mixed.validate_extraction(
                {"claims": claims}, text, school="合成学校", course_id=1, term="2026春",
            )
        return
    if failure == "embedded_fact":
        claims.pop(1)

    report = ai_review_mixed.validate_extraction(
        {"claims": claims}, text, school="合成学校", course_id=1, term="2026春",
    )
    coverage = report["coverage"]
    assert coverage["complete"] is (expected_gap is None)
    if expected_gap is None:
        assert [text[slice(*row["span"])] for row in report["claims"]] == [advice, EXAM, opinion, GRADE]
        assert report["claims"][0]["context_span"] == report["claims"][1]["context_span"]
        assert ai_review_mixed.segments(text)[1]["category_hint"] == "assessment_method"
    else:
        assert any(expected_gap in text[slice(*span)] for span in coverage["unresolved_spans"])
