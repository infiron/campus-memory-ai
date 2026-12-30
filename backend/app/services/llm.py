"""Shared chat admission, OpenAI-compatible transport, and review provenance."""

import asyncio
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import math
import re
from urllib.parse import urlsplit

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from ..config import settings
from ..database import SessionLocal
from ..models import CourseVerificationReport, FeedbackVerificationReport, LLMAdmissionState, LLMAttempt, utcnow

GLM_MODEL = "glm-4.7-flash"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


@dataclass(frozen=True)
class Profile:
    provider: str
    adapter: str
    endpoint: str
    key: str = field(repr=False)
    model: str
    revision: str
    timeout: float
    group: str
    prices: tuple[int, int] | None

    @property
    def identity(self) -> str:
        values = (self.provider, self.adapter, self.endpoint, self.model, self.revision)
        return sha256("\0".join(values).encode()).hexdigest()

    def provenance(self, reported: str | None) -> dict:
        return {"provider": self.provider, "model": self.model, "revision": self.revision or None,
                "reported_model": reported, "identity": self.identity}


def _profile(provider, adapter, base, key, model, revision, timeout, group, prices) -> Profile:
    address = urlsplit(base)
    local = address.hostname in LOCAL_HOSTS
    if (not address.hostname or address.username or address.password or address.query or address.fragment
            or (address.scheme != "https" and not (local and address.scheme == "http"))):
        raise ValueError("LLM endpoints require HTTPS or a loopback HTTP address")
    if adapter == "bigmodel" and (address.scheme != "https" or address.netloc != "open.bigmodel.cn"
                                  or address.path.rstrip("/") not in {"/api/paas/v4", "/api/paas/v4/chat/completions"}):
        raise ValueError("BigModel requires its standard HTTPS chat endpoint")
    if adapter not in {"openai", "bigmodel", "dashscope", "ollama"} or (not key and not (local and adapter == "ollama")):
        raise ValueError("Configure a supported LLM adapter and its own API key")
    if (not model or len(model) > 150 or len(revision) > 150 or not re.fullmatch(r"[A-Za-z0-9_.-]{1,50}", provider)
            or not 0 < timeout <= 120 or (group and not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", group))):
        raise ValueError("Invalid LLM profile identifiers or timeout")
    endpoint = base.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint += "/chat/completions"
    rates = None
    if prices:
        if not re.fullmatch(r"[0-9]{1,10},[0-9]{1,10}", prices):
            raise ValueError("LLM prices must be input,output micro-CNY per million tokens")
        left, right = prices.split(",")
        rates = (int(left), int(right))
    elif adapter == "ollama" and local:
        rates = (0, 0)
    return Profile(provider, adapter, endpoint, key, model, revision, timeout, group or address.hostname, rates)


def profiles() -> tuple[Profile | None, Profile | None]:
    if settings.llm_provider == "none":
        return None, None
    if settings.llm_provider != "openai_compatible":
        raise ValueError("LLM_PROVIDER must be openai_compatible or none")
    if (not 0 < settings.llm_stage_seconds <= 20 or min(settings.llm_max_concurrency,
            settings.llm_requests_per_minute, settings.llm_review_requests, settings.llm_breaker_seconds) < 1
            or min(settings.llm_daily_cost, settings.llm_review_cost) < 0):
        raise ValueError("Invalid LLM admission limits")
    primary = secondary = None
    if settings.llm_enabled:
        base = settings.ai_base_url or "https://open.bigmodel.cn/api/paas/v4"
        bigmodel = urlsplit(base).hostname == "open.bigmodel.cn"
        primary = _profile(
            settings.llm_primary_id or ("bigmodel" if bigmodel else "primary"),
            settings.llm_primary_adapter or ("bigmodel" if bigmodel else "openai"), base,
            settings.ai_api_key, settings.ai_model or (GLM_MODEL if bigmodel else ""), settings.llm_primary_revision,
            settings.ai_timeout_seconds, settings.llm_primary_group, settings.llm_primary_prices,
        )
    if settings.llm_secondary_base_url or settings.llm_secondary_model or settings.llm_secondary_api_key:
        if primary is None:
            raise ValueError("Configure a primary LLM before adding a secondary")
        secondary = _profile(
            settings.llm_secondary_id, settings.llm_secondary_adapter, settings.llm_secondary_base_url,
            settings.llm_secondary_api_key, settings.llm_secondary_model, settings.llm_secondary_revision,
            settings.llm_secondary_timeout_seconds, settings.llm_secondary_group, settings.llm_secondary_prices,
        )
        if primary.provider == secondary.provider and primary.endpoint == secondary.endpoint and primary.model == secondary.model:
            raise ValueError("Secondary LLM must use a different endpoint or model")
        if secondary.prices is None or (any(secondary.prices) and not (settings.llm_daily_cost and settings.llm_review_cost)):
            raise ValueError("Set secondary prices and both cost ceilings before enabling a paid secondary")
    return primary, secondary


def initialize_admission(db) -> None:
    if db.get(LLMAdmissionState, 1) is None:
        db.add(LLMAdmissionState(id=1, breakers={}))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()


@dataclass(frozen=True)
class ReviewDispatch:
    job_id: int | None
    stage: str
    authorize: Callable[[], str]
    course_report_id: int | None = None
    feedback_report_id: int | None = None
    local_only: bool = False


review_dispatch: ContextVar[ReviewDispatch | None] = ContextVar("llm_review_dispatch", default=None)


class Unavailable(RuntimeError):
    def __init__(self, reason: str, *, delay: int = 0, retry: bool = True, fallback: bool = True,
                 status: int | None = None, code: str | None = None):
        super().__init__(reason)
        self.reason, self.delay, self.retry, self.fallback = reason, delay, retry, fallback
        self.status, self.code = status, code


@dataclass(frozen=True)
class Reply:
    value: str
    provenance: dict


@dataclass(frozen=True)
class Structured:
    value: object
    provenance: dict


def _lock(db) -> LLMAdmissionState:
    db.execute(update(LLMAdmissionState).where(LLMAdmissionState.id == 1).values(id=1))
    row = db.get(LLMAdmissionState, 1)
    if row is None:
        raise Unavailable("verification_disabled", retry=False, fallback=False)
    return row


def _time_left(state: dict, now: datetime) -> int:
    return max(0, math.ceil((datetime.fromisoformat(state["until"]) - now).total_seconds())) if "until" in state else 0


def _cost(rates: tuple[int, int], input_tokens: int, output_tokens: int) -> int:
    return (rates[0] * input_tokens + rates[1] * output_tokens + 999_999) // 1_000_000


def _admit(profile: Profile, dispatch: ReviewDispatch | None, timeout: float, reserve: int) -> int:
    with SessionLocal.begin() as db:
        shared = _lock(db)
        now = utcnow()
        recent = now - timedelta(minutes=1)
        group_key = "quota:" + profile.group
        model_key = "model:" + profile.identity
        group = shared.breakers.get(group_key, {})
        model = shared.breakers.get(model_key, {})
        records = LLMAttempt
        if dispatch:
            if dispatch.feedback_report_id is not None:
                if db.get(FeedbackVerificationReport, dispatch.feedback_report_id) is None:
                    raise Unavailable("verification_disabled", retry=False, fallback=False)
                scope = records.feedback_report_id == dispatch.feedback_report_id
            elif dispatch.course_report_id is not None:
                run = db.get(CourseVerificationReport, dispatch.course_report_id)
                if run is None:
                    raise Unavailable("verification_disabled", retry=False, fallback=False)
                reports = select(CourseVerificationReport.id).where(
                    CourseVerificationReport.application_id == run.application_id,
                    CourseVerificationReport.application_version == run.application_version,
                )
                scope = records.course_report_id.in_(reports)
            else:
                scope = records.job_id == dispatch.job_id
            review = db.execute(select(func.count(), func.coalesce(func.sum(records.cost_micro_cny), 0))
                                .where(scope)).one()
            if review[0] >= settings.llm_review_requests or (
                settings.llm_review_cost and review[1] + reserve > settings.llm_review_cost
            ):
                raise Unavailable("verification_budget", retry=False, fallback=False)
        if settings.llm_daily_cost:
            today = now.replace(hour=0, minute=0, second=0, microsecond=0)
            spent = db.scalar(select(func.coalesce(func.sum(records.cost_micro_cny), 0))
                              .where(records.started_at >= today))
            if spent + reserve > settings.llm_daily_cost:
                raise Unavailable("verification_budget", retry=False, fallback=False)
        delay = max(_time_left(group, now), _time_left(model, now))
        if delay:
            raise Unavailable("verification_rate_limited", delay=delay)
        inflight = db.scalar(select(func.count()).select_from(records).where(
            records.quota_group == profile.group, records.finished_at.is_(None), records.expires_at > now,
        ))
        if inflight >= settings.llm_max_concurrency:
            raise Unavailable("verification_rate_limited", delay=2)
        count, oldest = db.execute(select(func.count(), func.min(records.started_at)).where(
            records.quota_group == profile.group, records.started_at > recent,
        )).one()
        if count >= settings.llm_requests_per_minute:
            raise Unavailable("verification_rate_limited", delay=max(1, math.ceil((oldest - recent).total_seconds())))
        attempt = records(job_id=dispatch.job_id if dispatch else None,
                          course_report_id=dispatch.course_report_id if dispatch else None,
                          feedback_report_id=dispatch.feedback_report_id if dispatch else None,
                          stage=dispatch.stage if dispatch else "interactive",
                          provider=profile.provider, model=profile.model, model_identity=profile.identity,
                          quota_group=profile.group, started_at=now, expires_at=now + timedelta(seconds=timeout + 2),
                          cost_micro_cny=reserve)
        db.add(attempt)
        db.flush()
        if "until" in model:
            shared.breakers = {**shared.breakers, model_key: {**model, "probe": attempt.id,
                                                              "until": attempt.expires_at.isoformat()}}
        return attempt.id


def _release(profile: Profile, attempt_id: int, error: Unavailable | None, actual_cost: int | None) -> None:
    with SessionLocal.begin() as db:
        shared = _lock(db)
        now = utcnow()
        attempt = db.get(LLMAttempt, attempt_id)
        attempt.finished_at = now
        attempt.outcome = (error.code or error.reason) if error else "response"
        if error:
            attempt.http_status = error.status
            attempt.retry_after_seconds = error.delay or None
        if actual_cost is not None:
            attempt.cost_micro_cny = actual_cost
        breakers = dict(shared.breakers)
        model_key = "model:" + profile.identity
        model = breakers.get(model_key, {})
        if error and error.status == 429 and error.code != "1305":
            group_key = "quota:" + profile.group
            previous = _time_left(breakers.get(group_key, {}), now)
            breakers[group_key] = {"until": (now + timedelta(seconds=max(previous, error.delay, 2))).isoformat()}
        if model.get("probe", attempt_id) == attempt_id and (
            "until" not in model or model.get("probe") == attempt_id
        ):
            if error is None:
                breakers.pop(model_key, None)
            elif error.code == "1305" or error.reason in {"verification_error", "verification_timeout"} or "probe" in model:
                count = model.get("failures", 0) + 1
                state = {"failures": count}
                if count >= 2 or error.code == "1305" or "probe" in model:
                    state["until"] = (now + timedelta(seconds=max(error.delay, settings.llm_breaker_seconds))).isoformat()
                breakers[model_key] = state
        shared.breakers = breakers


def _http_failure(response: httpx.Response, profile: Profile) -> Unavailable:
    code = None
    if profile.adapter == "bigmodel":
        try:
            value = response.json()["error"]["code"]
            if re.fullmatch(r"[0-9]{1,8}", str(value)):
                code = str(value)
        except (KeyError, ValueError, TypeError):
            pass
    header = response.headers.get("Retry-After", "")
    delay = 0
    try:
        if header:
            delay = int(header) if re.fullmatch(r"[0-9]{1,8}", header) else math.ceil(
                (parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds()
            )
    except (ValueError, TypeError, OverflowError):
        pass
    status = response.status_code
    if status == 429 and (profile.adapter != "bigmodel" or code in {None, "1302", "1305"}):
        return Unavailable("verification_rate_limited", delay=max(0, delay), status=status, code=code)
    if 500 <= status < 600:
        return Unavailable("verification_error", delay=max(0, delay), status=status, code=code)
    return Unavailable("verification_provider_rejected", retry=False, fallback=False, status=status, code=code)


async def _request(profile: Profile, payload: dict, timeout: float) -> dict:
    headers = {"Authorization": f"Bearer {profile.key}"} if profile.key else {}
    async with httpx.AsyncClient(timeout=timeout, trust_env=urlsplit(profile.endpoint).hostname not in LOCAL_HOSTS) as client:
        response = await client.post(profile.endpoint, json=payload, headers=headers)
    if not response.is_success:
        raise _http_failure(response, profile)
    return response.json()


async def _call(profile: Profile, messages: list[dict], temperature: float, max_tokens: int,
                timeout: float, dispatch: ReviewDispatch | None) -> Reply:
    if profile.prices is None and (settings.llm_daily_cost or (dispatch and settings.llm_review_cost)):
        raise Unavailable("verification_budget", retry=False)
    # Reserve from UTF-8 byte length plus framing before dispatch. Unknown usage retains the estimate.
    def input_size(content):
        if isinstance(content, str):
            return len(content.encode("utf-8"))
        # Multimodal attachment calls use server-rendered data URLs only.
        # A deliberately conservative byte estimate preserves the existing budget gate.
        if isinstance(content, list):
            total = 0
            for part in content:
                if part.get("type") == "text" and isinstance(part.get("text"), str):
                    total += len(part["text"].encode("utf-8"))
                elif part.get("type") == "image_url" and part.get("image_url", {}).get("url", "").startswith("data:image/jpeg;base64,"):
                    total += len(part["image_url"]["url"])
                else:
                    raise ValueError("Unsupported multimodal message")
            return total
        raise ValueError("Unsupported message content")
    input_bound = sum(input_size(item["content"]) + 32 for item in messages) + 128
    reserve = _cost(profile.prices, input_bound, max_tokens) if profile.prices is not None else 0
    deadline = asyncio.get_running_loop().time() + timeout
    attempt = _admit(profile, dispatch, timeout, reserve)
    error, actual = None, None
    try:
        if dispatch:
            status = dispatch.authorize()
            if status != "ready":
                raise Unavailable(status, retry=False, fallback=False)
        payload = {"model": profile.model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        if profile.adapter == "bigmodel" and profile.model == GLM_MODEL:
            payload.update(thinking={"type": "disabled"}, do_sample=temperature > 0)
        elif dispatch and profile.adapter == "dashscope" and profile.model in {"qwen4-max", "qwen4-35b-a3b"}:
            payload["enable_thinking"] = False
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            actual = 0
            raise Unavailable("verification_timeout")
        try:
            data = await asyncio.wait_for(_request(profile, payload, remaining), timeout=remaining)
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise Unavailable("verification_timeout") from exc
        except httpx.TransportError as exc:
            raise Unavailable("verification_error") from exc
        if not isinstance(data, dict):
            raise ValueError("Invalid LLM response envelope")
        usage = data.get("usage")
        if profile.prices is not None and isinstance(usage, dict):
            tokens = [usage.get(key) for key in ("prompt_tokens", "completion_tokens")]
            if all(type(value) is int and 0 <= value <= 10_000_000 for value in tokens):
                actual = _cost(profile.prices, *tokens)
        choice = data["choices"][0]
        result = choice["message"]["content"]
        if not isinstance(result, str) or not result.strip() or choice.get("finish_reason") in {"length", "content_filter"}:
            raise ValueError("Incomplete LLM response")
        reported = data.get("model")
        if not isinstance(reported, str) or not re.fullmatch(r"[A-Za-z0-9./_:@-]{1,150}", reported):
            reported = None
        return Reply(result, profile.provenance(reported))
    except Unavailable as exc:
        error = exc
        if exc.reason in {"submission_changed", "evidence_changed"}:
            actual = 0
        raise
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        error = Unavailable("verification_invalid_output", retry=False, fallback=False)
        raise error from exc
    except asyncio.CancelledError:
        error = Unavailable("verification_timeout")
        raise
    finally:
        _release(profile, attempt, error, actual)


async def chat(messages: list[dict], temperature: float = 0.1, *, max_tokens: int | None = None,
               attachment_vision: bool = False) -> Reply:
    primary, secondary = profiles()
    if attachment_vision:
        if not settings.attachment_vision_enabled:
            raise Unavailable("verification_disabled", retry=False, fallback=False)
        override = settings.attachment_vision_model
        if primary is not None and override and override != primary.model:
            if not re.fullmatch(r"[A-Za-z0-9./_:@-]{1,150}", override):
                raise Unavailable("verification_disabled", retry=False, fallback=False)
            # Same configured endpoint/auth and quota group; don't assume text-model pricing
            # applies to a separate vision model. Existing cost-budget guard rejects unpriced calls.
            primary = replace(primary, model=override, revision="", prices=None)
        secondary = None
    dispatch = review_dispatch.get()
    if primary is None:
        raise Unavailable("verification_disabled", retry=False, fallback=False)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + settings.llm_stage_seconds
    failures = []
    local_feedback = dispatch is not None and (dispatch.feedback_report_id is not None or dispatch.local_only)
    for profile in (primary, secondary if dispatch and settings.llm_review_fallback else None):
        if profile is None or (local_feedback and urlsplit(profile.endpoint).hostname not in LOCAL_HOSTS):
            continue
        remaining = deadline - loop.time()
        if remaining <= 0:
            break
        try:
            return await _call(profile, messages, temperature, max_tokens or 1500, min(profile.timeout, remaining), dispatch)
        except Unavailable as exc:
            if not exc.fallback:
                raise
            failures.append(exc)
        except SQLAlchemyError as exc:
            raise Unavailable("verification_error", fallback=False) from exc
    if failures:
        raise min(failures, key=lambda failure: (not failure.retry, failure.delay))
    if local_feedback:
        raise Unavailable("verification_local_provider_required", retry=False, fallback=False)
    raise Unavailable("verification_timeout")
