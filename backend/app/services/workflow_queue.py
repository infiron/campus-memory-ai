"""Durable course and feedback dispatch for the synthetic review worker."""

from contextvars import ContextVar
from dataclasses import dataclass
from datetime import timedelta
from uuid import uuid4

from fastapi import HTTPException, Response
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from ..config import settings
from ..course_management import lock_catalog
from ..database import SessionLocal
from ..models import AIWorkflowTask, CourseApplication, Feedback, OperationLog, SourceRecord, User, utcnow
from ..security import user_can_sign_in
from .account_setup import DEMO_USERNAMES

POLICY = "synthetic-workflow-v1"
MAX_ATTEMPTS = 3
MAX_REQUESTS = 2
LEASE_SECONDS = 90
TRANSIENT = {"verification_rate_limited", "verification_timeout", "verification_error",
             "verification_unavailable", "report_running"}


@dataclass(frozen=True)
class Lease:
    id: int
    token: str
    kind: str
    target: int
    revision: str
    initiator: int


active: ContextVar[Lease | None] = ContextVar("ai_workflow_lease", default=None)


def enabled() -> bool:
    return (settings.ai_workflow_orchestration and settings.seed_demo_data
            and settings.app_env.lower() in {"development", "test"})


def trusted_demo_user(user: User) -> bool:
    return enabled() and user.username in DEMO_USERNAMES and user_can_sign_in(user)


def _audit(db, task, event, actor_id=None):
    db.add(OperationLog(actor_id=actor_id, action=f"ai_workflow.{event}", target_type=task.kind,
        target_id=str(task.target_id), details={"task_id": task.id, "initiated_by": task.initiated_by,
        "actor_type": "human" if actor_id is not None else "system", "policy": task.policy,
        "state": task.state, "reason": task.reason, "report_id": task.report_id}))


def _enqueue(db, kind, target_id, revision, actor):
    prior = db.scalar(select(AIWorkflowTask.id).where(
        AIWorkflowTask.kind == kind, AIWorkflowTask.target_id == target_id,
        AIWorkflowTask.revision == revision, AIWorkflowTask.policy == POLICY))
    if prior is not None:
        return
    task = AIWorkflowTask(kind=kind, target_id=target_id, revision=revision, policy=POLICY,
                          initiated_by=actor.id)
    db.add(task)
    db.flush()
    _audit(db, task, "queued", actor.id)


def enqueue_course(db, row, actor):
    from . import course_verification as course

    if enabled() and course.enabled(row) and row.status == "pending_review":
        _enqueue(db, "course_application", row.id, course._snapshot(db, row)[2], actor)


def enqueue_feedback(db, case, actor):
    from . import feedback_verification as feedback

    if not enabled() or not feedback.eligible_case(case) or case.status != "pending":
        return
    context = feedback._context(db, case)
    if context.target.get("source_version") and context.hold not in {"evidence_unavailable", "version_unknown"}:
        _enqueue(db, "feedback", case.id, context.fingerprint, actor)


def latest_task(db: Session, kind: str, target_id: int):
    return db.scalar(select(AIWorkflowTask).where(
        AIWorkflowTask.kind == kind, AIWorkflowTask.target_id == target_id,
    ).order_by(AIWorkflowTask.id.desc()).limit(1))


def projection(task):
    return {"state": task.state, "reason": task.reason} if task is not None else None


def still_claimed(db, revision=None) -> bool:
    lease = active.get()
    if lease is None:
        return True
    task = db.get(AIWorkflowTask, lease.id, populate_existing=True)
    user = db.get(User, lease.initiator, populate_existing=True)
    return bool(enabled() and task and task.policy == POLICY and task.state == "running" and task.lease_token == lease.token
        and task.lease_until is not None and task.lease_until > utcnow()
        and (revision is None or revision == lease.revision) and user and user_can_sign_in(user))


def _claim() -> Lease | None:
    now = utcnow()
    with SessionLocal.begin() as db:
        lock_catalog(db)
        rows = db.scalars(select(AIWorkflowTask).where(AIWorkflowTask.policy == POLICY, or_(
            and_(AIWorkflowTask.state == "queued", AIWorkflowTask.available_at <= now),
            and_(AIWorkflowTask.state == "running", AIWorkflowTask.lease_until <= now),
        )).order_by(AIWorkflowTask.available_at, AIWorkflowTask.id).limit(20)).all()
        for row in rows:
            if row.attempts >= MAX_ATTEMPTS:
                row.state, row.reason = "held", "verification_unavailable"
                row.lease_token = row.lease_until = None
                _audit(db, row, "held")
                continue
            row.state, row.reason = "running", ""
            row.lease_token, row.lease_until = uuid4().hex, now + timedelta(seconds=LEASE_SECONDS)
            row.attempts += 1
            _audit(db, row, "claimed")
            return Lease(row.id, row.lease_token, row.kind, row.target_id, row.revision, row.initiated_by)
    return None


def _finish(lease, state, reason, report_id, delay=0):
    with SessionLocal.begin() as db:
        lock_catalog(db)
        task = db.get(AIWorkflowTask, lease.id)
        if task is None or task.lease_token != lease.token or task.state != "running":
            return
        if reason in TRANSIENT and task.attempts < MAX_ATTEMPTS:
            state = "queued"
            task.available_at = utcnow() + timedelta(seconds=max(5 * 2 ** (task.attempts - 1), min(delay, 3600)))
        task.state, task.reason, task.report_id = state, reason, report_id
        task.lease_token = task.lease_until = None
        _audit(db, task, "retry" if state == "queued" else state)


async def process_one() -> bool:
    if not enabled():
        return False
    lease = _claim()
    if not lease:
        return False
    token = active.set(lease)
    try:
        with SessionLocal() as db:
            actor = db.get(User, lease.initiator)
            if not still_claimed(db):
                result = {"state": "stale", "reason": "authorization_changed"}
            elif lease.kind == "course_application":
                from . import course_verification as course
                row = db.get(CourseApplication, lease.target)
                result = await course.run_task(db, row, actor, lease)
            else:
                from . import feedback_verification as feedback
                row = db.get(Feedback, lease.target)
                result = await feedback.run_task(db, row, actor, lease)
    except HTTPException:
        result = {"state": "stale", "reason": "target_changed"}
    finally:
        active.reset(token)
    state = result["state"]
    reason = result.get("task_reason") or (result.get("reason", "") if state == "unavailable" else "")
    if state == "unavailable":
        state = "held"
        reason = reason or "verification_unavailable"
    elif state == "stale":
        reason = reason or "target_changed"
    elif state == "completed" and (reason or (not result.get("governance") and result.get("finding") in {
        "evidence_unavailable", "scope_unresolved", "insufficient", "comparable_contradiction",
        "historical_difference", "citation_scope_mismatch", "irrelevant_evidence", "incorrect_quote", "citation_only",
    })):
        state, reason = "held", reason or result.get("finding") or "administrator_review"
    elif state not in {"held", "completed"}:
        if result.get("execution"):
            state, reason = "completed", ""
        else:
            state, reason = "held", reason or result.get("finding") or "administrator_review"
    _finish(lease, state, reason, result.get("id"), result.get("retry_after", 0))
    return True
