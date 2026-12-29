import asyncio
from dataclasses import replace
from datetime import timedelta
import json

import httpx
import pytest
from sqlalchemy import func, select

from app.models import AIPublication, AIReviewCheckpoint, Experience, LLMAdmissionState, LLMAttempt, utcnow
from app.services import ai_review, ai_review_mixed, ai_review_verification, llm
from test_ai42_mixed import ADVICE, EXAM, EXAM_SOURCES, extract, mixed, quality, report, verify
from test_ai4_decisions import actions, verified_submission
from test_ai3_verification import verifying
from test_ai2_claims import structured
from test_ai_review import make_due, pilot


@pytest.fixture
def configured(mixed, monkeypatch):
    monkeypatch.setattr(llm, "SessionLocal", mixed[1])
    monkeypatch.setattr(llm, "settings", replace(
        llm.settings, llm_provider="openai_compatible", ai_base_url="https://open.bigmodel.cn/api/paas/v4",
        ai_api_key="synthetic-primary", ai_model=llm.GLM_MODEL, llm_primary_prices="0,0",
        llm_primary_revision="accepted-test-version", llm_secondary_id="qwen", llm_secondary_adapter="openai",
        llm_secondary_base_url="https://secondary.example.test/compatible-mode/v1", llm_secondary_model="qwen-test",
        llm_secondary_api_key="synthetic-secondary", llm_secondary_prices="0,0",
    ))
    return mixed


def overload(profile):
    return llm._http_failure(httpx.Response(429, json={"error": {"code": "1305"}}), profile)


def run():
    return asyncio.run(ai_review.process_one(
        verifier=ai_review_verification.llm_verifier, mixed_extractor=ai_review_mixed.llm_mixed_extractor,
        mixed_quality=ai_review_mixed.llm_mixed_quality, require_llm_approval=True,
    ))


def completion(profile, output):
    return {"model": profile.model, "choices": [{"message": {"content": json.dumps(output, ensure_ascii=False)}}]}


async def valid_output(payload, stage):
    request = json.loads(payload["messages"][-1]["content"])
    if stage == "extraction":
        return await extract(request)
    if stage == "quality":
        return await quality(request)
    return await verify(request)


@pytest.mark.parametrize("adapter", ["openai", "dashscope"])
def test_overload_resumes_checkpoint_on_secondary_and_holds_execution(configured, monkeypatch, adapter):
    _, sessions, _ = configured
    exp_id, _ = verified_submission(configured, f"{ADVICE}。{EXAM}。", passages=EXAM_SOURCES)
    primary, _ = llm.profiles()
    monkeypatch.setattr(llm, "settings", replace(
        llm.settings, llm_review_approved_primary=primary.identity,
        llm_secondary_adapter=adapter, llm_secondary_model="qwen4-35b-a3b",
    ))
    calls = []

    async def transport(profile, payload, timeout):
        stage = llm.review_dispatch.get().stage
        calls.append((stage, profile.provider))
        if profile.provider == "qwen" and adapter == "dashscope":
            assert payload["enable_thinking"] is False
        else:
            assert "enable_thinking" not in payload
        if len(calls) == 2:
            raise overload(profile)
        if len(calls) == 3:
            raise llm.Unavailable("verification_timeout")
        return completion(profile, await valid_output(payload, stage))

    monkeypatch.setattr(llm, "_request", transport)
    assert run()
    with sessions() as db:
        checkpoint = db.scalar(select(AIReviewCheckpoint))
        assert checkpoint.plan["payload"]["provider_stages"]["extraction"]["provider"] == primary.provider
    make_due(sessions, exp_id)
    assert run()
    assert calls == [("extraction", "bigmodel"), ("batch_1", "bigmodel"), ("batch_1", "qwen"),
                     ("batch_1", "qwen"), ("quality", "qwen")]
    outcome = report(configured, exp_id)
    assert outcome["decision"]["action"] == "publish" and not outcome["decision"]["executed"]
    assert outcome["execution_block"] == "provider_not_approved"
    assert outcome["provider_attempts"][1]["outcome"] == "1305"
    assert outcome["provider_stages"]["batch_1"]["provider"] == "qwen"
    with sessions() as db:
        assert db.get(Experience, exp_id).status == "pending_review"
        assert db.scalar(select(AIPublication)) is None
    assert not run()


def test_approved_primary_keeps_atomic_synthetic_execution(configured, monkeypatch):
    exp_id, _ = verified_submission(configured, EXAM, passages=EXAM_SOURCES)
    primary, _ = llm.profiles()
    monkeypatch.setattr(llm, "settings", replace(llm.settings, llm_review_approved_primary=primary.identity))

    async def transport(profile, payload, timeout):
        assert profile.key == "synthetic-primary"
        assert payload["thinking"] == {"type": "disabled"}
        return completion(profile, await valid_output(payload, llm.review_dispatch.get().stage))

    monkeypatch.setattr(llm, "_request", transport)
    assert run()
    assert report(configured, exp_id)["decision"]["executed"]
    assert not run()
    with configured[1]() as db:
        assert db.scalar(select(func.count()).select_from(AIPublication)) == 1


def test_budget_survives_retry_and_interactive_never_uses_secondary(configured, monkeypatch):
    exp_id, _ = verified_submission(configured, ADVICE, passages=[])
    monkeypatch.setattr(llm, "settings", replace(llm.settings, llm_review_requests=2))
    calls = []

    async def transport(profile, payload, timeout):
        calls.append(profile.provider)
        if profile.adapter == "bigmodel":
            raise overload(profile)
        raise llm.Unavailable("verification_timeout")

    monkeypatch.setattr(llm, "_request", transport)
    assert run()
    make_due(configured[1], exp_id)
    assert run()
    assert calls == ["bigmodel", "qwen"]
    outcome = report(configured, exp_id)
    assert outcome["verification"]["reason"] == "verification_budget"
    assert outcome["decision"]["action"] == "hold"
    with pytest.raises(llm.Unavailable):
        asyncio.run(llm.chat([{"role": "user", "content": "合成"}]))
    assert calls == ["bigmodel", "qwen"]


def test_half_open_allows_only_one_probe_and_shares_quota(configured, monkeypatch):
    primary, _ = llm.profiles()
    counterpart = replace(primary, model="glm-4.5-flash")
    sessions = configured[1]
    attempt = llm._admit(primary, None, 4, 0)
    llm._release(primary, attempt, overload(primary), None)
    with sessions.begin() as db:
        state = db.get(LLMAdmissionState, 1)
        state.breakers = {"model:" + primary.identity: {"failures": 1,
                          "until": (utcnow() - timedelta(seconds=1)).isoformat()}}
    probe = llm._admit(primary, None, 4, 0)
    with pytest.raises(llm.Unavailable):
        llm._admit(primary, None, 4, 0)
    monkeypatch.setattr(llm, "settings", replace(llm.settings, llm_max_concurrency=1))
    with pytest.raises(llm.Unavailable):
        llm._admit(counterpart, None, 4, 0)
    llm._release(primary, probe, None, 0)
    assert llm._admit(counterpart, None, 4, 0)


def test_bad_schema_does_not_trigger_failover(configured, monkeypatch):
    exp_id, _ = verified_submission(configured, ADVICE, passages=[])
    calls = []

    async def transport(profile, payload, timeout):
        calls.append(profile.provider)
        return completion(profile, {"invalid": True})

    monkeypatch.setattr(llm, "_request", transport)
    for index in range(ai_review.MAX_ATTEMPTS):
        if index:
            make_due(configured[1], exp_id)
        assert run()
    assert calls == ["bigmodel"] * ai_review.MAX_ATTEMPTS
    assert report(configured, exp_id)["decision"]["action"] == "hold"


def test_explicit_cost_ceilings_reserve_and_reconcile(configured, monkeypatch):
    primary, _ = llm.profiles()
    monkeypatch.setattr(llm, "settings", replace(llm.settings, llm_daily_cost=20))
    attempt = llm._admit(primary, None, 4, 20)
    with pytest.raises(llm.Unavailable, match="verification_budget"):
        llm._admit(primary, None, 4, 1)
    llm._release(primary, attempt, None, 5)
    second = llm._admit(primary, None, 4, 15)
    llm._release(primary, second, overload(primary), None)
    with configured[1]() as db:
        assert db.scalar(select(func.sum(LLMAttempt.cost_micro_cny))) == 20


def test_retry_after_for_account_limit_is_shared(configured):
    primary, _ = llm.profiles()
    alternate = replace(primary, model="glm-4.5-flash")
    response = httpx.Response(429, json={"error": {"code": "1302"}}, headers={"Retry-After": "120"})
    failure = llm._http_failure(response, primary)
    assert failure.delay == 120
    attempt = llm._admit(primary, None, 5, 0)
    llm._release(primary, attempt, failure, None)
    with pytest.raises(llm.Unavailable) as caught:
        llm._admit(alternate, None, 5, 0)
    assert 115 <= caught.value.delay <= 120



def test_evidence_revoked_after_primary_error_is_not_sent_to_secondary(configured, monkeypatch):
    client, sessions, users = configured
    exp_id, sources = verified_submission(configured, EXAM, passages=EXAM_SOURCES)
    calls = []

    async def transport(profile, payload, timeout):
        stage = llm.review_dispatch.get().stage
        calls.append((stage, profile.provider))
        if stage == "batch_1":
            response = client.put(f"/api/sources/{sources[0]}/permission", headers=users["admin"],
                                  json={"permission": "link_only", "reason": "合成测试撤销许可"})
            assert response.status_code == 200
            raise overload(profile)
        return completion(profile, await valid_output(payload, stage))

    monkeypatch.setattr(llm, "_request", transport)
    assert run()
    assert calls == [("extraction", "bigmodel"), ("batch_1", "bigmodel")]
    with sessions() as db:
        assert db.get(Experience, exp_id).status == "pending_review"
        assert db.scalar(select(AIPublication)) is None



def test_dashscope_does_not_change_interactive_qwen_requests(configured, monkeypatch):
    monkeypatch.setattr(llm, "settings", replace(
        llm.settings, llm_primary_adapter="dashscope", ai_model="qwen4-35b-a3b",
        ai_base_url="https://dashscope.example.test/compatible-mode/v1",
    ))

    async def transport(profile, payload, timeout):
        assert profile.adapter == "dashscope"
        assert "enable_thinking" not in payload
        return completion(profile, {"ok": True})

    monkeypatch.setattr(llm, "_request", transport)
    reply = asyncio.run(llm.chat([{"role": "user", "content": "合成输入"}]))
    assert json.loads(reply.value) == {"ok": True}
