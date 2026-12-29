"""Owner appeals and a read-only administrator exception projection."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session

from ..course_management import admin_role, lock_catalog
from ..database import get_db
from ..models import (
    AIPublication, AIReviewJob, AIReviewReport, AIWorkflowTask, CourseApplication, CourseAutomaticAdmission,
    Experience, Feedback, OperationLog, User, WorkflowAppeal, utcnow,
)
from ..security import get_current_user
from .input_policy import privacy_warnings
from . import workflow_queue

router = APIRouter(prefix="/api/ai-workflow")
MAX_CASES = 100
RecordID = Annotated[int, Path(ge=1, le=2**63 - 1)]
EXPERIENCE_DECISIONS = {"experience.return", "experience.reject", "experience.unpublish", "ai4.suspend"}
COURSE_DECISIONS = {"course_application.return", "course_application.reject", "course_application.auto_returned",
                    "course_verification.auto_suspend"}
FEEDBACK_DECISIONS = {"maintained", "updated", "disputed", "withdrawn"}


class AppealRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision_id: int = Field(strict=True, ge=1, le=2**63 - 1)
    reason: str = Field(min_length=5, max_length=1000)


class AppealOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    outcome: Literal["upheld", "revalidation_needed", "restoration_review"]
    reason: str = Field(min_length=5, max_length=1000)


def _eligible(log):
    if not log or log.result != "success" or not log.target_id.isdecimal():
        return False
    return ((log.target_type == "experience" and log.action in EXPERIENCE_DECISIONS)
            or (log.target_type == "course_application" and log.action in COURSE_DECISIONS)
            or (log.target_type == "course" and log.action == "course_verification.auto_suspend"
                and isinstance(log.details.get("application_id"), int))
            or (log.target_type == "feedback" and log.action == "feedback.handle"
                and log.details.get("status") in FEEDBACK_DECISIONS))


def _owned_decisions(owner_id):
    return select(OperationLog).where(or_(
        (OperationLog.target_type == "experience") & OperationLog.action.in_(EXPERIENCE_DECISIONS)
        & OperationLog.target_id.in_(select(cast(Experience.id, String)).where(Experience.submitter_id == owner_id, Experience.demo_data.is_(True))),
        (OperationLog.target_type == "course_application") & OperationLog.action.in_(COURSE_DECISIONS)
        & OperationLog.target_id.in_(select(cast(CourseApplication.id, String)).where(CourseApplication.applicant_id == owner_id, CourseApplication.demo_data.is_(True))),
        (OperationLog.target_type == "course") & (OperationLog.action == "course_verification.auto_suspend")
        & OperationLog.details["application_id"].as_integer().in_(select(CourseApplication.id).where(
            CourseApplication.applicant_id == owner_id, CourseApplication.demo_data.is_(True),
            cast(CourseApplication.course_id, String) == OperationLog.target_id)),
        (OperationLog.target_type == "feedback") & (OperationLog.action == "feedback.handle")
        & OperationLog.target_id.in_(select(cast(Feedback.id, String)).where(Feedback.user_id == owner_id, Feedback.demo_review.is_(True))),
    ))


def _target(log):
    if log.target_type == "course":
        return "course_application", log.details["application_id"]
    return log.target_type, int(log.target_id)


def _current_owner(db, workflow, target, owner):
    model, attribute = {"experience": (Experience, "submitter_id"), "course_application": (CourseApplication, "applicant_id"),
                        "feedback": (Feedback, "user_id")}[workflow]
    row = db.get(model, target)
    return row is not None and getattr(row, attribute) == owner


def _pilot():
    if not workflow_queue.enabled():
        raise HTTPException(404, "合成流程试点未启用。")


def _view(appeal):
    return {"id": appeal.id, "decision_id": appeal.decision_id, "workflow": appeal.workflow, "target_id": appeal.target_id,
            "reason": appeal.reason, "outcome": appeal.outcome, "outcome_reason": appeal.outcome_reason,
            "created_at": appeal.created_at, "resolved_at": appeal.resolved_at}


def _audit(db, appeal, who, action):
    db.add(OperationLog(actor_id=who.id, target_type="workflow_appeal", target_id=str(appeal.id), action=action,
        details={"decision_id": appeal.decision_id, "workflow": appeal.workflow, "target_id": appeal.target_id,
                 "outcome": appeal.outcome}))


@router.get("/appeals")
def owner_appeals(response: Response, db: Session = Depends(get_db), actor: User = Depends(get_current_user)):
    _pilot()
    response.headers["Cache-Control"] = "private, no-store"
    rows = list(db.scalars(select(WorkflowAppeal).where(WorkflowAppeal.owner_id == actor.id)
                           .order_by(WorkflowAppeal.id.desc()).limit(MAX_CASES)))
    appealed = {row.decision_id for row in rows}
    decisions = [row for row in db.scalars(_owned_decisions(actor.id).order_by(OperationLog.id.desc()).limit(MAX_CASES))
                 if _eligible(row) and row.id not in appealed]
    return {"appeals": [_view(row) for row in rows if _current_owner(db, row.workflow, row.target_id, actor.id)],
            "decisions": [{"id": row.id, "workflow": _target(row)[0], "target_id": _target(row)[1],
                           "action": row.action, "created_at": row.created_at} for row in decisions]}


@router.post("/appeals", status_code=201)
def create_appeal(body: AppealRequest, response: Response, db: Session = Depends(get_db),
                  actor: User = Depends(get_current_user)):
    _pilot()
    if privacy_warnings(body.reason):
        raise HTTPException(422, "请移除申诉中的私人联系方式。")
    lock_catalog(db)
    decision = db.scalar(_owned_decisions(actor.id).where(OperationLog.id == body.decision_id))
    if not _eligible(decision):
        raise HTTPException(404, "决定不存在或当前不可申诉。")
    response.headers["Cache-Control"] = "private, no-store"
    prior = db.scalar(select(WorkflowAppeal).where(WorkflowAppeal.owner_id == actor.id,
                                                  WorkflowAppeal.decision_id == decision.id))
    if prior:
        if prior.reason != body.reason:
            raise HTTPException(409, "已对该决定提交申诉。")
        return _view(prior)
    workflow, target_id = _target(decision)
    row = WorkflowAppeal(owner_id=actor.id, decision_id=decision.id, workflow=workflow,
                         target_id=target_id, reason=body.reason)
    db.add(row)
    db.flush()
    _audit(db, row, actor, "workflow_appeal.open")
    db.commit()
    return _view(row)


@router.patch("/appeals/{appeal_id}")
def resolve_appeal(appeal_id: RecordID, body: AppealOutcome, response: Response, db: Session = Depends(get_db),
                   actor: User = Depends(admin_role)):
    _pilot()
    if privacy_warnings(body.reason):
        raise HTTPException(422, "请移除处理理由中的私人联系方式。")
    lock_catalog(db)
    row = db.get(WorkflowAppeal, appeal_id)
    if row is None or not _current_owner(db, row.workflow, row.target_id, row.owner_id):
        raise HTTPException(404, "申诉不存在或已失效。")
    if row.owner_id == actor.id or _current_owner(db, row.workflow, row.target_id, actor.id):
        raise HTTPException(403, "不能处理本人的申诉。")
    if row.workflow == "feedback":
        from .feedback import self_review
        if self_review(db, db.get(Feedback, row.target_id), actor.id):
            raise HTTPException(403, "不能处理涉及本人内容的申诉。")
    if row.outcome:
        if (row.outcome, row.outcome_reason, row.resolved_by) != (body.outcome, body.reason, actor.id):
            raise HTTPException(409, "申诉已处理。")
    else:
        row.outcome, row.outcome_reason = body.outcome, body.reason
        row.resolved_by, row.resolved_at = actor.id, utcnow()
        _audit(db, row, actor, "workflow_appeal.resolve")
        db.commit()
    response.headers["Cache-Control"] = "private, no-store"
    return _view(row)


@router.get("/exceptions")
def exceptions(response: Response, db: Session = Depends(get_db), actor: User = Depends(admin_role)):
    _pilot()
    response.headers["Cache-Control"] = "private, no-store"
    from . import course_verification as course, feedback_verification as feedback
    from ..models import CourseVerificationReport, FeedbackVerificationReport

    latest = select(func.max(AIWorkflowTask.id)).group_by(AIWorkflowTask.kind, AIWorkflowTask.target_id)
    tasks = db.scalars(select(AIWorkflowTask).where(AIWorkflowTask.id.in_(latest),
        AIWorkflowTask.state.in_(("held", "stale"))).order_by(AIWorkflowTask.id.desc()).limit(MAX_CASES))
    cases = []
    for task in tasks:
        evidence = []
        report_id = None
        if task.kind == "course_application":
            row = db.get(CourseApplication, task.target_id)
            if not row or not row.demo_data or row.status not in course.OPEN_STATES or row.applicant_id == actor.id:
                continue
            saved = db.get(CourseVerificationReport, task.report_id) if task.report_id else None
            if saved and course._view(db, row, saved)["state"] != "stale":
                report_id = saved.id
                evidence = [{"official_evidence_id": item.id} for item in course._selected_evidence(db, row)
                            if item.facts.get("authorized_for_ai")]
        else:
            row = db.get(Feedback, task.target_id)
            from .feedback import self_review
            if not row or not row.demo_review or row.status != "pending" or self_review(db, row, actor.id):
                continue
            saved = db.get(FeedbackVerificationReport, task.report_id) if task.report_id else None
            if saved:
                context = feedback._context(db, row)
                if saved.fingerprint == context.fingerprint and saved.state != "stale":
                    report_id = saved.id
                    cited = {item["source_id"] for claim in saved.result.get("comparisons", [])
                             for item in claim.get("evidence", []) if item.get("span")}
                    evidence = [{"source_id": sid} for sid in sorted(cited & context.sources.keys())]
        cases.append({"workflow": task.kind, "target_id": task.target_id, "state": task.state, "reason": task.reason,
                      "report_id": report_id, "evidence": evidence, "responsible_role": "admin"})

    last_review = select(func.max(AIReviewJob.id)).group_by(AIReviewJob.experience_id)
    for job, report, exp in db.execute(select(AIReviewJob, AIReviewReport, Experience)
            .join(Experience, Experience.id == AIReviewJob.experience_id)
            .outerjoin(AIReviewReport, AIReviewReport.job_id == AIReviewJob.id)
            .where(AIReviewJob.id.in_(last_review), Experience.demo_data.is_(True),
                   Experience.status == "pending_review", Experience.submitter_id != actor.id)
            .order_by(AIReviewJob.id.desc()).limit(MAX_CASES)):
        decision = ((report.claim_payload or {}).get("decision") or {}) if report else {}
        if not decision and job.state not in {"failed", "obsolete", "completed"}:
            continue
        evidence = []
        if report and job.revision == exp.ai_review_revision:
            from .ai_review import _current_sources, _submission_version
            if job.submission_version == _submission_version(exp):
                evidence = [{"source_id": sid} for sid in sorted(_current_sources(db, exp, report.snapshot, job.policy_version))]
        cases.append({"workflow": "experience", "target_id": exp.id, "state": "held",
                      "reason": decision.get("reason") or job.reason or "administrator_review",
                      "report_id": report.id if report and evidence else None, "evidence": evidence,
                      "responsible_role": "admin"})

    suspended = db.execute(select(AIPublication, Experience).join(Experience)
        .where(AIPublication.suspended_at.is_not(None), AIPublication.closed_at.is_(None),
               Experience.submitter_id != actor.id).order_by(AIPublication.id.desc()).limit(MAX_CASES))
    for row, exp in suspended:
        if any(entry["workflow"] == "experience" and entry["target_id"] == exp.id for entry in cases):
            continue
        cases.append({"workflow": "experience", "target_id": exp.id, "state": "suspended",
                      "reason": "evidence_threshold_lost", "report_id": None, "evidence": [], "responsible_role": "admin"})
    for row, application in db.execute(select(CourseAutomaticAdmission, CourseApplication).join(CourseApplication).where(
        CourseAutomaticAdmission.suspended_at.is_not(None), CourseApplication.applicant_id != actor.id,
    ).limit(MAX_CASES)):
        cases.append({"workflow": "course_application", "target_id": application.id, "state": "suspended",
                      "reason": "authorized_evidence_required", "report_id": None, "evidence": [], "responsible_role": "admin"})
    appeals = db.scalars(select(WorkflowAppeal).where(WorkflowAppeal.owner_id != actor.id, WorkflowAppeal.outcome.is_(None))
                         .order_by(WorkflowAppeal.id).limit(MAX_CASES))
    cases = cases[:MAX_CASES]
    for item in cases:
        logs = db.scalars(select(OperationLog).where(OperationLog.target_type == item["workflow"],
            OperationLog.target_id == str(item["target_id"])).order_by(OperationLog.id.desc()).limit(5))
        item["history"] = [{"id": log.id, "action": log.action, "created_at": log.created_at} for log in logs]
        item["next_action"] = ({"experience": "review_experience", "course_application": "review_course",
                               "feedback": "review_feedback"}[item["workflow"]])
        item["restoration_available"] = item["state"] == "suspended"
    return {"exceptions": cases, "appeals": [_view(row) for row in appeals]}
