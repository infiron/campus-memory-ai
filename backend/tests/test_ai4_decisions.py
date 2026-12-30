import asyncio
from dataclasses import replace

import pytest
from sqlalchemy import func, select

from app import main
from app.models import AIAutomatedEvidenceRequest, AIPublication, Experience, OperationLog, SourceRecord, User
from app.services import ai_review
from app.services.permission_records import SourceAuthorization, record_permission_basis
from test_ai3_verification import compare, enqueue, verifying
from test_ai2_claims import structured
from test_ai_review import get_review, pilot

EXAM = "期末考试采用闭卷笔试"


@pytest.fixture
def actions(verifying, monkeypatch):
    for module in (ai_review, main):
        monkeypatch.setattr(module, "settings", replace(module.settings, ai_review_action_mode="synthetic"))
    return verifying


def witness(text, path):
    return (text, {
        "url": "https://example.test/" + path, "link_status": "verified", "claim_group": "期末考核方式",
        "claim_review": {"scope": "term_specific", "origin": "independent"},
    })


def verified_submission(pilot, raw=EXAM, *, passages=None):
    if passages is None:
        passages = [witness("期末考试安排为闭卷笔试", "one"), witness("期末考试采用闭卷笔试形式", "two")]
    exp_id, ids = enqueue(pilot, raw, passages)
    _, sessions, _ = pilot
    with sessions.begin() as db:
        admin = db.scalar(select(User).where(User.username == "admin_demo"))
        for source_id in ids:
            row = db.get(SourceRecord, source_id)
            row.course_name = row.course.name
            if row.url:
                record_permission_basis(db, row, SourceAuthorization(
                    permission_grantor="合成授权人", permission_usage="授权合成测试",
                    permission_reference=f"人工核查-{source_id}",
                ), admin, row.permission)
    return exp_id, ids


def decision(pilot, exp_id):
    return get_review(pilot, exp_id).json()["report"]["claim_review"]["decision"]


def test_recommendation_mode_keeps_a_qualified_submission_pending(verifying):
    _, sessions, _ = verifying
    exp_id, _ = verified_submission(verifying)
    assert asyncio.run(ai_review.process_one(verifier=compare))
    assert decision(verifying, exp_id)["action"] == "publish"
    assert not decision(verifying, exp_id)["executed"]
    with sessions() as db:
        exp = db.get(Experience, exp_id)
        assert exp.status == "pending_review" and exp.source is None


def test_pilot_publishes_then_suspends_when_last_required_origin_changes(actions):
    client, sessions, users = actions
    exp_id, sources = verified_submission(actions, passages=[
        witness("期末考试安排为闭卷笔试", "one"),
        witness("期末考试采用闭卷笔试形式", "two"),
        witness("期末考试进行闭卷笔试测验", "three"),
    ])
    assert asyncio.run(ai_review.process_one(verifier=compare))
    assert decision(actions, exp_id)["executed"]
    with sessions() as db:
        exp = db.get(Experience, exp_id)
        published_id = exp.source.id
        assert exp.status == "published" and exp.source.claim_review is None
        assert db.scalar(select(func.count(AIPublication.id))) == 1

    route = f"/api/sources/{published_id}"
    assert client.get(route).status_code == 200
    for index, source_id in enumerate(sources[:2]):
        result = client.put(f"/api/sources/{source_id}/permission", headers=users["admin"],
                            json={"permission": "link_only", "reason": "合成测试：撤回正文许可"})
        assert result.status_code == 200, result.text
        assert client.get(route).status_code == (200 if index == 0 else 404)
        with sessions() as db:
            assert db.get(Experience, exp_id).status == ("published" if index == 0 else "pending_review")
    assert not asyncio.run(ai_review.process_one())
    assert not asyncio.run(ai_review.process_one())
    with sessions() as db:
        exp = db.get(Experience, exp_id)
        assert (exp.status, exp.source.status) == ("pending_review", "withdrawn")
        log = db.scalar(select(OperationLog).where(OperationLog.action == "ai4.suspend"))
        assert log.actor_id is None and log.details["reason"] == "evidence_threshold_lost"
    queue = client.get(f"/api/review/queue?experience_id={exp_id}", headers=users["reviewer"]).json()
    assert queue["results"][0]["review_reason"].startswith("支持自动发布的证据已变更")


def test_automatic_supplement_reply_uses_existing_route_and_stops_after_one(actions):
    client, sessions, users = actions
    exp_id, _ = verified_submission(actions, passages=[witness("期末考试安排为闭卷笔试", "one")])
    assert asyncio.run(ai_review.process_one(verifier=compare))
    assert decision(actions, exp_id)["action"] == "request_evidence"
    row = next(row for row in client.get("/api/experiences/mine", headers=users["contributor"]).json()["results"]
               if row["id"] == exp_id)
    assert row["status"] == "needs_more_evidence"
    request = row["evidence_requests"][-1]
    assert request["actor"] == "automated"
    route = f"/api/experiences/{exp_id}/evidence-requests/{request['id']}/reply"
    for _ in range(2):
        reply = client.post(route, headers=users["contributor"], json={"description": "我还没有找到另一项获准的资料。"})
        assert reply.status_code == 200
    assert asyncio.run(ai_review.process_one(verifier=compare))
    assert decision(actions, exp_id)["reason"] == "automatic_request_used"
    with sessions() as db:
        assert db.get(Experience, exp_id).status == "pending_review"
        assert db.scalar(select(func.count(AIAutomatedEvidenceRequest.id))) == 1


@pytest.mark.parametrize("kind", ["cold", "advice", "uncovered", "copy", "unavailable"])
def test_incomplete_or_uncorroborated_cases_never_publish(actions, kind):
    _, sessions, _ = actions
    raw, passages = EXAM, None
    if kind == "cold":
        passages = []
    elif kind == "advice":
        raw, passages = "我建议先做错题。", []
    elif kind == "uncovered":
        raw += "。OK"
    elif kind == "copy":
        passages = [witness("期末考试采用闭卷笔试", "one"), witness("期末考试采用闭卷笔试", "two")]
    exp_id, _ = verified_submission(actions, raw, passages=passages)
    assert asyncio.run(ai_review.process_one(verifier=None if kind == "unavailable" else compare))
    assert decision(actions, exp_id)["action"] == ("request_evidence" if kind == "copy" else "hold")
    with sessions() as db:
        exp = db.get(Experience, exp_id)
        assert exp.status in {"pending_review", "needs_more_evidence"} and exp.source is None


def test_only_admin_with_documented_resolution_can_publish_conflict(actions):
    client, _, users = actions
    exp_id, _ = verified_submission(actions, passages=[
        witness("期末考试安排为闭卷笔试", "one"), witness("期末考试安排为开卷笔试", "two"),
    ])
    assert asyncio.run(ai_review.process_one(verifier=compare))
    assert decision(actions, exp_id)["reason"] == "evidence_conflict"
    path = f"/api/experiences/{exp_id}/review"
    approve = {"action": "approve", "claim_group": "期末考核方式"}
    with_resolution = approve | {"conflict_resolution": "已核对当期正式通知及撤回的旧版附件。"}
    assert client.post(path, headers=users["reviewer"], json=with_resolution).status_code == 403
    assert client.post(path, headers=users["admin"], json=approve).status_code == 422
    assert client.post(path, headers=users["admin"], json=with_resolution | {"unresolved_conflict": True}).status_code == 422
    assert client.post(path, headers=users["admin"], json=with_resolution).json()["experience"]["status"] == "published"


def test_human_publication_wins_over_inflight_recommendation(actions):
    client, sessions, users = actions
    exp_id, _ = verified_submission(actions)

    async def run_manual_first(request):
        response = client.post(f"/api/experiences/{exp_id}/review", headers=users["reviewer"],
                               json={"action": "approve", "claim_group": "人工核对期末考核"})
        assert response.status_code == 200, response.text
        return await compare(request)

    assert asyncio.run(ai_review.process_one(verifier=run_manual_first))
    with sessions() as db:
        exp = db.get(Experience, exp_id)
        assert exp.status == "published" and exp.source.created_by is not None
        assert db.scalar(select(func.count(AIPublication.id))) == 0


def test_automatic_publication_and_dependencies_roll_back_together(actions, monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError

    _, sessions, _ = actions
    exp_id, _ = verified_submission(actions)
    original = ai_review.apply_decision

    def fail_after_apply(*args):
        original(*args)
        raise SQLAlchemyError("simulated failure before commit")

    monkeypatch.setattr(ai_review, "apply_decision", fail_after_apply)
    with pytest.raises(SQLAlchemyError):
        asyncio.run(ai_review.process_one(verifier=compare))
    with sessions() as db:
        exp = db.get(Experience, exp_id)
        assert exp.status == "pending_review" and exp.source is None
        assert db.scalar(select(func.count(AIPublication.id))) == 0
        assert db.scalar(select(func.count(OperationLog.id)).where(OperationLog.action == "ai4.publish")) == 0


def test_private_attachment_prevents_automatic_publication(actions):
    from hashlib import sha256
    from app.models import ExperienceAttachment, utcnow
    _, sessions, _ = actions
    exp_id, _ = verified_submission(actions)
    original = "合成审核附件".encode()
    with sessions.begin() as db:
        db.add(ExperienceAttachment(experience_id=exp_id, filename="review.txt", media_type="text/plain",
                                    byte_size=len(original), content=original, sha256=sha256(original).hexdigest(),
                                    submitted_at=utcnow()))
    assert asyncio.run(ai_review.process_one(verifier=compare))
    result = decision(actions, exp_id)
    assert result["action"] == "hold" and result["reason"] == "private_attachment_manual_review"
    assert not result["executed"]
    with sessions() as db:
        exp = db.get(Experience, exp_id)
        assert exp.status == "pending_review" and exp.source is None
        assert db.scalar(select(func.count(AIPublication.id))) == 0
