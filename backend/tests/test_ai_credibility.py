from dataclasses import replace

import pytest
from sqlalchemy import func, select

from app import main
from app.models import AIClaimScoreReview, AIPublication, Experience, OperationLog, User
from app.services import ai_credibility, ai_review
from test_ai42_mixed import ADVICE, EXAM, EXAM_SOURCES, GRADE, GRADE_SOURCES, PERSONAL, mixed, quality, run
from test_ai4_decisions import actions, verified_submission, witness
from test_ai3_verification import verifying
from test_ai2_claims import structured
from test_ai_review import get_review, pilot


@pytest.fixture
def credibility(mixed, monkeypatch):
    monkeypatch.setattr(ai_credibility, "settings", replace(ai_credibility.settings, ai_review_credibility=True))
    for module in (ai_review, main):
        monkeypatch.setattr(module, "settings", replace(module.settings, ai_review_action_mode="recommend"))
    return mixed


def route(exp_id):
    return f"/api/experiences/{exp_id}/ai-credibility"


def state(pilot, exp_id):
    client, _, roles = pilot
    response = client.get(route(exp_id), headers=roles["reviewer"])
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "private, no-store"
    return response.json()


def request(pilot, exp_id, view, claim_id, selected=(), *, outcome="assessed", material=True, expected=200):
    client, _, roles = pilot
    claim = next(row for row in view["claims"] if row["id"] == claim_id)
    saved = claim["confirmation"]
    result = client.put(f"{route(exp_id)}/{claim_id}", headers=roles["reviewer"],
                        json={"report_id": view["report_id"], "prior_id": saved["id"] if saved else None,
                              "support_ids": list(selected), "outcome": outcome, "material": material,
                              "basis": "已人工比较合成原文、适用范围和已登记依据"})
    assert result.status_code == expected, result.text
    return result.json()


def test_claims_use_the_lowest_confirmed_fact_and_current_score_is_unchanged(credibility):
    client, sessions, roles = credibility
    exp_id, ids = verified_submission(
        credibility, f"{ADVICE}，因为{EXAM}。{PERSONAL}。{GRADE}。",
        passages=EXAM_SOURCES + GRADE_SOURCES,
    )
    run()
    view = state(credibility, exp_id)
    assert view["state"] == "awaiting_confirmation" and view["score_a"] is None
    assert view["suggestions"]["scenario_quotes"] == [PERSONAL]
    assert view["suggestions"]["actionable_quotes"] == [ADVICE]
    assert [row["kind"] for row in view["claims"]] == ["advice", "fact", "subjective", "fact"]
    first = request(credibility, exp_id, view, 2, ids[:2])
    assert first["score_a"] is None
    request(credibility, exp_id, view, 2, ids[:2], expected=409)
    result = request(credibility, exp_id, first, 4, ids[2:])
    assert result["score_a"] == 80 and result["current"] is None
    result = request(credibility, exp_id, result, 4, ids[2:3])
    assert result["score_a"] == 50 and result["score"] is None

    approval = client.post(f"/api/experiences/{exp_id}/review", headers=roles["reviewer"],
                           json={"action": "approve", "claim_group": "合成课程独立审阅"})
    assert approval.status_code == 200, approval.text
    with sessions() as db:
        source_id = db.get(Experience, exp_id).source.id
        assert db.scalar(select(func.count(AIPublication.id))) == 0
    scoring = client.get("/api/credibility", headers=roles["reviewer"]).json()
    public_before = next(row for row in scoring["results"] if row["source_id"] == source_id)
    result = state(credibility, exp_id)
    assert result["current"]["score"] == public_before["score"]
    revised = request(credibility, exp_id, result, 4, ids[2:])
    current = revised["current"]
    assert revised["score"] == round(0.40 * 80 + 0.25 * current["score_s"]
                                     + 0.20 * current["score_t"] + 0.15 * current["score_d"], 1)
    scoring = client.get("/api/credibility", headers=roles["reviewer"]).json()
    public_after = next(row for row in scoring["results"] if row["source_id"] == source_id)
    assert public_before == public_after


def test_material_conflict_cannot_be_averaged_or_silently_dismissed(credibility):
    exp_id, ids = verified_submission(credibility, f"{EXAM}。{GRADE}。", passages=(
        EXAM_SOURCES + GRADE_SOURCES + [witness("期末考试采用开卷笔试", "opposing")]))
    run()
    view = state(credibility, exp_id)
    assert view["claims"][0]["opposition_ids"] == [ids[-1]]
    request(credibility, exp_id, view, 1, expected=422)
    confirmed = request(credibility, exp_id, view, 1, outcome="conflict")
    result = request(credibility, exp_id, confirmed, 2, ids[2:4])
    assert result["state"] == "conflict" and result["score_a"] == 20


@pytest.mark.parametrize("text", [ADVICE, PERSONAL, PERSONAL + "。我觉得另一部分学起来很轻松。"])
def test_purely_nonfactual_content_does_not_need_witnesses(credibility, text):
    exp_id, _ = verified_submission(credibility, text, passages=[])
    run()
    view = state(credibility, exp_id)
    assert view["state"] == "no_material_fact" and view["score_a"] is None


@pytest.mark.parametrize("kind", ["historical", "offering", "unsupported"])
def test_scope_and_insufficient_support(credibility, kind):
    passages = []
    if kind == "historical":
        text, data = witness("期末考试采用开卷笔试", "old")
        passages = [(text, data | {"term": "2025秋"})]
    raw = "本班" + EXAM if kind == "offering" else EXAM
    exp_id, ids = verified_submission(credibility, raw, passages=passages)
    run()
    view = state(credibility, exp_id)
    claim = view["claims"][0]
    assert not claim["support_ids"] and not claim["opposition_ids"]
    if kind == "offering":
        request(credibility, exp_id, view, 1, expected=422)
        assert request(credibility, exp_id, view, 1, outcome="unresolved")["state"] == "held"
    else:
        assert claim["historical_difference"] == (kind == "historical")
        assert request(credibility, exp_id, view, 1)["score_a"] == 50


def test_possible_shared_origins_require_review(credibility):
    exp_id, ids = verified_submission(credibility, EXAM, passages=EXAM_SOURCES)

    async def flag(value):
        output = await quality(value)
        keys = [item["evidence_id"] for item in value["similarity_candidates"]][:2]
        return output | {"shared_origins": [{"evidence_ids": keys}]}

    run(checks=flag)
    view = state(credibility, exp_id)
    assert len(view["shared_origins"]) == 1
    request(credibility, exp_id, view, 1, ids, expected=422)
    assert request(credibility, exp_id, view, 1, ids[:1])["score_a"] == 50


def test_revocation_masks_candidate_and_rejects_stale_confirmation(credibility):
    client, sessions, roles = credibility
    exp_id, ids = verified_submission(credibility, EXAM, passages=EXAM_SOURCES)
    run()
    view = state(credibility, exp_id)
    view = request(credibility, exp_id, view, 1, ids)
    assert view["score_a"] == 80
    revoked = client.put(f"/api/sources/{ids[0]}/permission", headers=roles["admin"],
                         json={"permission": "link_only", "reason": "撤销合成证据授权"})
    assert revoked.status_code == 200, revoked.text
    assert state(credibility, exp_id) == {"state": "stale"}
    request(credibility, exp_id, view, 1, ids, expected=409)
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(AIClaimScoreReview)) == 1
        assert db.scalar(select(func.count()).select_from(OperationLog)
                         .where(OperationLog.action == "ai_credibility.confirm")) == 1


def test_reviewer_only_synthetic_pilot_and_disabled_states(credibility, monkeypatch):
    client, sessions, roles = credibility
    exp_id, _ = verified_submission(credibility, EXAM, passages=[])
    run()
    for role in ("contributor", "reader"):
        assert client.get(route(exp_id), headers=roles[role]).status_code == 403
    assert "credibility_pilot" not in get_review(credibility, exp_id, "contributor").json()
    assert get_review(credibility, exp_id).json()["credibility_pilot"]
    with sessions.begin() as db:
        exp = db.get(Experience, exp_id)
        reviewer_id = db.scalar(select(User.id).where(User.username == "reviewer_demo"))
        exp.submitter_id = reviewer_id
    assert client.get(route(exp_id), headers=roles["reviewer"]).status_code == 404
    with sessions.begin() as db:
        db.get(Experience, exp_id).demo_data = False
    assert client.get(route(exp_id), headers=roles["admin"]).status_code == 404
    with sessions.begin() as db:
        db.get(Experience, exp_id).demo_data = True
    monkeypatch.setattr(ai_credibility, "settings", replace(ai_credibility.settings, ai_review_credibility=False))
    assert client.get(route(exp_id), headers=roles["admin"]).status_code == 404


def test_automatically_published_source_cannot_become_a_witness(credibility, monkeypatch):
    _, sessions, _ = credibility
    monkeypatch.setattr(ai_review, "settings", replace(ai_review.settings, ai_review_action_mode="synthetic"))
    first, _ = verified_submission(credibility, EXAM, passages=EXAM_SOURCES[:2])
    with sessions.begin() as db:
        db.get(Experience, first).submitter_id = db.scalar(select(User.id).where(User.username == "admin_demo"))
    run()
    with sessions.begin() as db:
        source = db.get(Experience, first).source
        assert db.scalar(select(AIPublication.id)) is not None
        auto_id = source.id
        source.claim_review = {"scope": "term_specific", "origin": "independent"}
    monkeypatch.setattr(ai_review, "settings", replace(ai_review.settings, ai_review_action_mode="recommend"))
    exp_id, _ = verified_submission(credibility, EXAM, passages=[])
    run()
    report = get_review(credibility, exp_id).json()["report"]["claim_review"]
    assert auto_id in {row["source_id"] for row in report["claims"][0]["verification"]["judgments"]}
    view = state(credibility, exp_id)
    assert auto_id not in view["claims"][0]["support_ids"]
    request(credibility, exp_id, view, 1, [auto_id], expected=422)


def test_public_activation_keeps_conflict_warning_after_evidence_changes(credibility, monkeypatch):
    from app.models import SourceRecord

    client, sessions, roles = credibility
    monkeypatch.setattr(ai_credibility, "settings", replace(ai_credibility.settings, ai_public_credibility=True))
    exp_id, ids = verified_submission(credibility, f"{EXAM}。{GRADE}。", passages=(
        EXAM_SOURCES + GRADE_SOURCES + [witness("期末考试采用开卷笔试", "opposing-fi1")]))
    run()
    first = request(credibility, exp_id, state(credibility, exp_id), 1, outcome="conflict")
    request(credibility, exp_id, first, 2, ids[2:4])
    approval = client.post(f"/api/experiences/{exp_id}/review", headers=roles["reviewer"],
                           json={"action": "approve", "claim_group": "合成 FI-1 可信度"})
    assert approval.status_code == 200, approval.text
    view = state(credibility, exp_id)
    body = {"report_id": view["report_id"], **view["activation"]}
    endpoint = route(exp_id) + "/activation"
    assert client.post(endpoint, json=body).status_code == 401
    from sqlalchemy import event
    from app.models import AICredibilityActivation

    def fail_activation(session, *_):
        if any(isinstance(item, AICredibilityActivation) for item in session.new):
            raise RuntimeError("FI-1 rollback fixture")

    event.listen(sessions, "before_flush", fail_activation)
    try:
        with pytest.raises(RuntimeError, match="FI-1 rollback fixture"):
            client.post(endpoint, json=body, headers=roles["reviewer"])
    finally:
        event.remove(sessions, "before_flush", fail_activation)
    with sessions() as db:
        assert db.scalar(select(func.count(AICredibilityActivation.id))) == 0
        assert db.scalar(select(func.count(OperationLog.id)).where(
            OperationLog.action == "ai_credibility.activate")) == 0
    activated = client.post(endpoint, json=body, headers=roles["reviewer"])
    assert activated.status_code == 200, activated.text
    assert client.post(endpoint, json=body, headers=roles["reviewer"]).status_code == 409
    with sessions() as db:
        source_id = db.get(Experience, exp_id).source.id

    def row():
        return next(item for item in client.get("/api/credibility").json()["results"]
                    if item["source_id"] == source_id)

    current = row()
    assert current["score_a"] == 20 and current["agreement"]["ai_assessment"] == "current"
    assert not current["most_credible"]
    with monkeypatch.context() as disabled:
        disabled.setattr(ai_credibility, "settings",
                         replace(ai_credibility.settings, ai_public_credibility=False))
        assert row()["agreement"]["unresolved_conflict"] and not row()["most_credible"]

    reviewed = request(credibility, exp_id, state(credibility, exp_id), 1, ids[:2],
                       outcome="dismissed_conflict")
    assert row()["agreement"]["ai_assessment"] == "pending_revalidation"
    assert not row()["most_credible"]
    response = client.post(endpoint, json={"report_id": reviewed["report_id"], **reviewed["activation"]},
                           headers=roles["reviewer"])
    assert response.status_code == 200, response.text
    assert row()["agreement"]["ai_conflict_resolved"]
    assert not row()["agreement"]["unresolved_conflict"]

    conflict = request(credibility, exp_id, state(credibility, exp_id), 1, outcome="conflict")
    response = client.post(endpoint, json={"report_id": conflict["report_id"], **conflict["activation"]},
                           headers=roles["reviewer"])
    assert response.status_code == 200, response.text
    with sessions.begin() as db:
        db.get(SourceRecord, ids[-1]).permission = "prohibited"
    stale = row()
    assert stale["score_a"] == 50
    assert stale["agreement"]["ai_assessment"] == "evidence_unavailable"
    assert stale["agreement"]["unresolved_conflict"] and not stale["most_credible"]
    assert stale["ranking"]["badge_reason"] == "conflict"


def test_public_activation_is_used_in_detail_search_and_replay(credibility, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from app.models import AnswerRecord

    client, sessions, roles = credibility
    monkeypatch.setattr(ai_credibility, "settings", replace(ai_credibility.settings, ai_public_credibility=True))
    exp_id, ids = verified_submission(credibility, f"{EXAM}。{GRADE}。", passages=EXAM_SOURCES + GRADE_SOURCES)
    run()
    first = request(credibility, exp_id, state(credibility, exp_id), 1, ids[:2])
    request(credibility, exp_id, first, 2, ids[2:3])
    approval = client.post(f"/api/experiences/{exp_id}/review", headers=roles["reviewer"],
                           json={"action": "approve", "claim_group": "期末考核方式"})
    assert approval.status_code == 200, approval.text
    view = state(credibility, exp_id)
    assert view["score_a"] == 50 and view["activation"]
    body = {"report_id": view["report_id"], **view["activation"]}
    endpoint = route(exp_id) + "/activation"
    owner = roles["contributor"]
    assert client.post(endpoint, json=body, headers=owner).status_code in (403, 404)
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: client.post(endpoint, json=body, headers=roles["reviewer"]), range(2)))
    assert sorted(response.status_code for response in outcomes) == [200, 409]
    with sessions() as db:
        exp = db.get(Experience, exp_id)
        source_id, course_id, term = exp.source.id, exp.course_id, exp.term
    detail = client.get(f"/api/sources/{source_id}", headers=owner).json()
    assert detail["score_a"] == 50 and detail["agreement"]["ai_assessment"] == "current"
    exp_detail = client.get(f"/api/experiences/{exp_id}", headers=owner).json()
    assert exp_detail["credibility"]["score"] == detail["score"]
    listing = client.get("/api/sources", params={"course_id": course_id}, headers=owner).json()["results"]
    assert next(row for row in listing if row["id"] == source_id)["score"] == detail["score"]

    async def cite(question, evidence):
        assert any(row["id"] == source_id and row["score_a"] == 50 for row in evidence)
        return "期末考试采用闭卷笔试。[1]", "evidence-template", [source_id]

    monkeypatch.setattr(main, "answer_from_evidence", cite)
    answer = client.post("/api/qa", json={"course_id": course_id, "term": term, "question": EXAM},
                         headers=owner)
    assert answer.status_code == 200, answer.text
    response = answer.json()
    assert response["citations"][0]["score"] == detail["score"]
    with sessions() as db:
        snapshot = db.get(AnswerRecord, response["answer_id"]).score_replay
        assert snapshot["calculation_version"] == 2
        assert len(snapshot["groups"][0]["rows"]) > 1
    historic = client.get(f"/api/answers/{response['answer_id']}", headers=owner).json()
    assert historic["citations"][0]["replay_status"] == "verified"
