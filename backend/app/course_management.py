from hashlib import sha256
from typing import Literal
from unicodedata import normalize
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .database import get_db
from .audit_privacy import domain_details, record_domain_details
from .models import Course, CourseApplication, CourseAutomaticAdmission, CourseCatalogState, Experience, OperationLog, SourceRecord, User, utcnow
from .security import has_role, require_roles
from .services.input_policy import privacy_warnings, validate_source_url

router = APIRouter(prefix="/api")
applicant_role = require_roles("ordinary_user")
application_history_role = require_roles("ordinary_user", "reviewer", "admin")
reviewer_role = require_roles("reviewer", "admin")
admin_role = require_roles("admin")
OPEN_STATES = ("pending_review", "pending_admin")


class CourseIdentity(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    school: str = Field("", max_length=160)
    name: str = Field("", max_length=160)
    code: str = Field("", max_length=40)


class CourseFields(CourseIdentity):
    department: str = Field("", max_length=160)
    default_term: str = Field("", max_length=80)
    evidence_note: str = Field("", max_length=2000)
    evidence_url: str = Field("", max_length=2000)
    reason: str = Field("", max_length=2000)


class Version(BaseModel):
    version: int = Field(ge=1)


class CourseEdit(CourseFields, Version):
    pass


class CourseToggle(Version):
    active: bool
    reason: str = Field(min_length=2, max_length=2000)


class Decision(Version):
    action: Literal["verify", "return", "reject", "approve", "direct_approve"]
    reason: str = Field("", max_length=2000)
    verification: str = Field("", max_length=2000)
    existing_course_id: int | None = Field(None, ge=1)
    verification_report_id: int | None = Field(None, ge=1, le=2**63 - 1)
    acknowledge_course_verification_exception: bool = False


def initialize_catalog_lock(db: Session) -> None:
    if db.get(CourseCatalogState, 1) is None:
        db.add(CourseCatalogState(id=1))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()


def lock_catalog(db: Session) -> None:
    # Serialize decisions and catalog writes before evaluating duplicate and status rules.
    db.execute(update(CourseCatalogState).where(CourseCatalogState.id == 1)
               .values(revision=CourseCatalogState.revision + 1))


def key(value: str) -> str:
    return "".join(normalize("NFKC", value).casefold().split())


def identity_match(left, right) -> Literal["same_code", "same_name_missing_code"] | None:
    if key(left.school) != key(right.school):
        return None
    left_code, right_code = key(left.code), key(right.code)
    if left_code and right_code:
        return "same_code" if left_code == right_code else None
    return "same_name_missing_code" if key(left.name) == key(right.name) else None


def duplicate(left, right) -> bool:
    return identity_match(left, right) is not None


def matching_courses(db: Session, fields, exclude: int | None = None):
    for course in db.scalars(select(Course).order_by(Course.id)):
        match = identity_match(course, fields)
        if course.id != exclude and match is not None:
            yield course, match


def find_course(db: Session, fields, exclude: int | None = None):
    return next((course for course, _ in matching_courses(db, fields, exclude)), None)


def matching_applications(db: Session, fields, exclude: int | None = None, applicant_id: int | None = None):
    query = select(CourseApplication).where(CourseApplication.status.in_(OPEN_STATES)).order_by(CourseApplication.id)
    if applicant_id is not None:
        query = query.where(CourseApplication.applicant_id == applicant_id)
    for entry in db.scalars(query):
        if entry.id != exclude and duplicate(entry, fields):
            yield entry


def unique_application(db: Session, fields, exclude: int | None = None, applicant_id: int | None = None) -> None:
    entry = next(matching_applications(db, fields, exclude, applicant_id), None)
    if entry is not None:
        reference = f" CA-{entry.id:04d}" if applicant_id == entry.applicant_id else ""
        raise HTTPException(409, f"相同课程已有在途申请{reference}，请等待处理")


def check_identity(fields) -> None:
    if not any(char.isalnum() for char in fields.school) or not any(char.isalnum() for char in fields.name):
        raise HTTPException(422, "请填写可识别的学校和课程名称")


def check_fields(fields, *, complete: bool = False, require_evidence: bool = True) -> None:
    if complete:
        check_identity(fields)
    if complete and require_evidence and not (len(fields.evidence_note) >= 2 or fields.evidence_url):
        raise HTTPException(422, "请填写可核查的验证说明或提供官方链接")
    if fields.evidence_url:
        validate_source_url(fields.evidence_url)
    if privacy_warnings(" ".join((fields.evidence_note, fields.reason))):
        raise HTTPException(422, "请先移除验证材料中的联系方式等个人信息")


def audit(db, actor, action, target, target_id, **details):
    if actor is None:
        details["actor_type"] = "system"
    operation = OperationLog(actor_id=actor.id if actor is not None else None,
                             action=action, target_type=target, target_id=str(target_id),
                             result="success", details=details)
    db.add(operation)
    if "reason" in details or "verification" in details:
        record_domain_details(db, operation, details)


@router.get("/admin/courses/{course_id}/history")
def course_audit_history(course_id: int, db: Session = Depends(get_db), user: User = Depends(admin_role)):
    if not db.get(Course, course_id):
        raise HTTPException(404, "课程不存在")
    rows = db.scalars(select(OperationLog).where(OperationLog.target_type == "course",
        OperationLog.target_id == str(course_id)).order_by(OperationLog.id))
    return [{"id": row.id, "actor_id": row.actor_id, "action": row.action,
             "created_at": row.created_at, "details": domain_details(db, row)} for row in rows]


def application_view(row, *, include_review_basis: bool = False):
    return {
        "id": row.id, "application_code": f"CA-{row.id:04d}", "applicant_id": row.applicant_id,
        "school": row.school, "name": row.name, "code": row.code, "department": row.department,
        "default_term": row.default_term, "evidence_note": row.evidence_note, "evidence_url": row.evidence_url,
        "reason": row.reason, "status": row.status, "version": row.version,
        "course_id": row.course_id, "reviewer_id": row.reviewer_id if include_review_basis else None,
        "reviewed_at": row.reviewed_at, "verification": row.verification if include_review_basis else "",
        "decided_by": row.decided_by if include_review_basis else None, "decided_at": row.decided_at,
        "decision_note": row.decision_note, "decision_stage": row.decision_stage,
        "submitted_at": row.submitted_at, "created_at": row.created_at, "updated_at": row.updated_at,
    }


def catalog_view(course):
    return {name: getattr(course, name) for name in (
        "id", "school", "name", "code", "department", "default_term", "active",
        "evidence_note", "evidence_url", "version",
    )}


def application_for_update(db, application_id, version, *, owner=None):
    lock_catalog(db)
    row = db.get(CourseApplication, application_id)
    if not row or (owner is not None and row.applicant_id != owner):
        raise HTTPException(404, "申请不存在或不可访问")
    if row.version != version:
        raise HTTPException(409, "申请已更新，请刷新后操作")
    return row


def course_for_update(db, course_id, version):
    lock_catalog(db)
    course = db.get(Course, course_id)
    if not course:
        raise HTTPException(404, "课程不存在")
    if course.version != version:
        raise HTTPException(409, "课程已更新，请刷新后操作")
    return course


@router.post("/course-applications", status_code=201)
def create_application(body: CourseFields, request_id: UUID | None = Header(None, alias="Idempotency-Key"),
                       db: Session = Depends(get_db), user: User = Depends(applicant_role)):
    check_fields(body)
    if request_id is not None:
        digest = sha256(body.model_dump_json().encode("utf-8")).hexdigest()
        # The catalog lock serializes lookup and commit across workers without a new table.
        lock_catalog(db)
        receipt = db.scalar(select(OperationLog).where(
            OperationLog.action == "course_application.create",
            OperationLog.target_type == "course_application",
            OperationLog.actor_id == user.id,
            OperationLog.details["request_id"].as_string() == request_id.hex,
        ))
        if receipt is not None:
            if receipt.details["request_digest"] != digest:
                raise HTTPException(409, "此保存请求已用于其他内容，请核对原草稿后再试。")
            row = db.get(CourseApplication, int(receipt.target_id))
            if row is None or row.applicant_id != user.id:
                raise HTTPException(409, "原申请已不可用，请从我的记录核对。")
            result = application_view(row)
            db.rollback()
            return result

    from .services.workflow_queue import trusted_demo_user
    row = CourseApplication(applicant_id=user.id, demo_data=trusted_demo_user(user), **body.model_dump())
    db.add(row)
    if request_id is not None:
        db.flush()
        audit(db, user, "course_application.create", "course_application", row.id,
              request_id=request_id.hex, request_digest=digest)
    db.commit()
    return application_view(row)


@router.get("/course-applications/mine")
def list_mine(db: Session = Depends(get_db), user: User = Depends(application_history_role)):
    query = (select(CourseApplication, Course).outerjoin(Course, Course.id == CourseApplication.course_id)
             .where(CourseApplication.applicant_id == user.id)
             .order_by(CourseApplication.updated_at.desc(), CourseApplication.id.desc()))
    from .services import workflow_queue
    def progress(row, course):
        if not workflow_queue.enabled() or not row.demo_data:
            return {}
        current = workflow_queue.projection(workflow_queue.latest_task(db, "course_application", row.id))
        if course and course.active:
            restored = db.scalar(select(OperationLog.id).where(
                OperationLog.target_type == "course", OperationLog.target_id == str(course.id),
                OperationLog.action == "course.visibility",
                OperationLog.details["application_id"].as_integer() == row.id,
            ).limit(1))
            if restored:
                current = {"state": "restored", "reason": ""}
        return {"workflow_progress": current}

    return {"results": [application_view(row) | {"linked_course": {
        "id": course.id, "name": course.name, "active": course.active,
    } if course is not None else None} | progress(row, course) for row, course in db.execute(query)]}


@router.get("/course-applications/queue")
def list_queue(stage: Literal["pending_review", "pending_admin"] = "pending_review",
               db: Session = Depends(get_db), user: User = Depends(reviewer_role)):
    if stage == "pending_admin" and not has_role(user, "admin"):
        raise HTTPException(403, "只有管理员可查看待确认队列")
    from .services.course_verification import enabled

    rows = db.scalars(select(CourseApplication).where(CourseApplication.status == stage)
                      .order_by(CourseApplication.submitted_at, CourseApplication.id))
    results = []
    for row in rows:
        candidates = matching_summaries(db, row)
        results.append(application_view(row, include_review_basis=True) | {
            "candidate": candidates[0] if candidates else None, "candidates": candidates,
            "course_verification_pilot": enabled(row) and row.applicant_id != user.id,
        })
    return {"results": results}


def matching_summaries(db, row):
    candidates = [{"id": course.id, "name": course.name, "school": course.school, "code": course.code,
                   "active": course.active, "match": match} for course, match in matching_courses(db, row)]
    return sorted(candidates, key=lambda item: (item["match"] != "same_code", not item["active"], item["id"]))


@router.post("/course-applications/check-matches")
def check_application_matches(body: CourseIdentity, db: Session = Depends(get_db), user: User = Depends(applicant_role)):
    check_identity(body)
    courses = matching_summaries(db, body)
    applications = list(matching_applications(db, body))
    return {
        "courses": [{key: value for key, value in course.items() if key != "active"} for course in courses if course["active"]],
        "inactive_match": any(not course["active"] for course in courses),
        "pending_match": bool(applications),
        "own_pending_codes": [f"CA-{entry.id:04d}" for entry in applications if entry.applicant_id == user.id],
    }


@router.patch("/course-applications/{application_id}")
def edit_application(application_id: int, body: CourseEdit,
                     db: Session = Depends(get_db), user: User = Depends(applicant_role)):
    check_fields(body)
    row = application_for_update(db, application_id, body.version, owner=user.id)
    if row.status not in {"draft", "returned"}:
        raise HTTPException(409, "仅草稿或退回申请可以编辑")
    for name, value in body.model_dump(exclude={"version"}).items():
        setattr(row, name, value)
    row.version += 1
    row.updated_at = utcnow()
    db.commit()
    return application_view(row)


@router.post("/course-applications/{application_id}/submit")
def submit_application(application_id: int, body: Version,
                       db: Session = Depends(get_db), user: User = Depends(applicant_role)):
    row = application_for_update(db, application_id, body.version, owner=user.id)
    if row.status not in {"draft", "returned"}:
        raise HTTPException(409, "该申请当前不能提交")
    check_fields(row, complete=True)
    courses = matching_summaries(db, row)
    if courses:
        if any(course["active"] for course in courses):
            raise HTTPException(409, "已有匹配课程，请核对课程编号并使用已有课程")
        raise HTTPException(409, "存在已停用的匹配课程，请联系管理员核实")
    unique_application(db, row, exclude=row.id)
    before = row.status
    row.status = "pending_review"
    row.submitted_at = row.updated_at = utcnow()
    row.reviewer_id = row.reviewed_at = row.decided_by = row.decided_at = None
    row.verification = row.decision_note = row.decision_stage = ""
    row.version += 1
    audit(db, user, "course_application.submit", "course_application", row.id, before=before, after=row.status)
    from .services.workflow_queue import enqueue_course
    db.flush()
    enqueue_course(db, row, user)
    db.commit()
    return application_view(row)


def create_course_row(db, fields):
    row = Course(school=fields.school, code=fields.code, name=fields.name, department=fields.department,
                 default_term=fields.default_term, evidence_note=fields.evidence_note, evidence_url=fields.evidence_url)
    db.add(row)
    db.flush()
    return row


@router.post("/course-applications/{application_id}/decision")
def decide(application_id: int, body: Decision, db: Session = Depends(get_db), user: User = Depends(reviewer_role)):
    row = application_for_update(db, application_id, body.version)
    before, action = row.status, body.action
    reason, verification = body.reason.strip(), body.verification.strip()
    admin = has_role(user, "admin")
    if user.id == row.applicant_id:
        raise HTTPException(403, "申请人不能审核或确认自己的课程申请")
    if (action in {"approve", "direct_approve"} or before == "pending_admin") and not admin:
        raise HTTPException(403, "此步骤需要管理员权限")
    allowed = {"pending_review": {"verify", "return", "reject", "direct_approve"},
               "pending_admin": {"approve", "return", "reject"}}
    if action not in allowed.get(before, set()):
        raise HTTPException(409, "申请状态不允许执行此操作")
    if (action in {"return", "reject", "direct_approve"} and len(reason) < 2
            or action in {"verify", "direct_approve"} and len(verification) < 2):
        raise HTTPException(422, "请填写处理理由或课程核实依据")
    if privacy_warnings(reason + " " + verification):
        raise HTTPException(422, "请移除处理意见中的私人联系方式")
    if body.existing_course_id and action not in {"approve", "direct_approve"}:
        raise HTTPException(422, "仅在最终确认时可以关联已有课程")

    if body.verification_report_id is not None:
        if action not in {"approve", "direct_approve"} or body.existing_course_id is not None:
            raise HTTPException(422, "课程核查建议仅用于管理员确认新课程")
        from .services.course_verification import check_confirmation
        check_confirmation(db, row, body.verification_report_id)
    manual_exception = False
    if action in {"approve", "direct_approve"} and body.verification_report_id is None:
        from .services.course_verification import requires_manual_exception
        manual_exception = requires_manual_exception(db, row)
        if manual_exception and (not body.acknowledge_course_verification_exception or len(reason) < 2):
            raise HTTPException(409, "请确认已人工核对冲突或失效建议，并填写例外处理理由")

    now = utcnow()
    stage = "confirm" if before == "pending_admin" or action == "direct_approve" else "review"
    if before == "pending_review":
        row.reviewer_id, row.reviewed_at = user.id, now
    else:
        row.decided_by, row.decided_at = user.id, now
    if action in {"verify", "direct_approve"}:
        row.verification = verification
    if action == "verify":
        row.status = "pending_admin"
    elif action in {"return", "reject"}:
        row.status = "returned" if action == "return" else "rejected"
    else:
        check_fields(row, complete=True)
        if body.existing_course_id:
            course = db.get(Course, body.existing_course_id)
            if not course or not course.active or not duplicate(course, row):
                raise HTTPException(409, "只能关联学校及课程范围匹配的启用课程")
        else:
            existing = find_course(db, row)
            if existing:
                raise HTTPException(409, f"已存在相同范围的课程 #{existing.id}，请核实并关联，或先恢复停用课程")
            course = create_course_row(db, row)
            audit(db, user, "course.create", "course", course.id, application_id=row.id,
                  new=catalog_view(course), reason=reason or "根据已记录的课程核实依据确认")
        row.status, row.course_id = "approved", course.id
        row.decided_by, row.decided_at = user.id, now
    row.decision_note, row.decision_stage = reason, stage
    row.version += 1
    row.updated_at = now
    audit(db, user, f"course_application.{action}", "course_application", row.id,
          before=before, after=row.status, reason=reason, verification=verification, course_id=row.course_id,
          **({"verification_report_id": body.verification_report_id} if body.verification_report_id else {}),
          **({"course_verification_exception": True} if manual_exception else {}))
    db.commit()
    return application_view(row, include_review_basis=True)


def catalog_rows(db: Session, school: str, query: str, status: str, actor: User):
    experiences = select(func.count(Experience.id)).where(Experience.course_id == Course.id).scalar_subquery()
    sources = select(func.count(SourceRecord.id)).where(SourceRecord.course_id == Course.id).scalar_subquery()
    from .services.course_verification import enabled
    stmt = (select(Course, experiences, sources, CourseAutomaticAdmission, CourseApplication)
            .outerjoin(CourseAutomaticAdmission, CourseAutomaticAdmission.course_id == Course.id)
            .outerjoin(CourseApplication, CourseAutomaticAdmission.application_id == CourseApplication.id)
            .order_by(Course.school, Course.name, Course.id))
    if status != "all":
        stmt = stmt.where(Course.active.is_(status == "active"))
    return [
        catalog_view(course) | {"experience_count": exp_count, "source_count": source_count}
        | ({"synthetic_admission": {"application_id": application.id, "suspended": admission.suspended_at is not None}}
           if application and enabled(application) and application.applicant_id != actor.id else {})
        for course, exp_count, source_count, admission, application in db.execute(stmt)
        if key(school) in key(course.school) and (key(query) in key(course.name) or key(query) in key(course.code))
    ]


@router.get("/admin/courses")
def list_catalog(school: str = Query("", max_length=160), q: str = Query("", max_length=160),
                 status: Literal["all", "active", "inactive"] = "all",
                 db: Session = Depends(get_db), user: User = Depends(admin_role)):
    return {"results": catalog_rows(db, school, q, status, user)}


@router.post("/admin/courses", status_code=201)
def register_course(body: CourseFields, db: Session = Depends(get_db), user: User = Depends(admin_role)):
    check_fields(body, complete=True)
    lock_catalog(db)
    if len(body.reason) < 2:
        raise HTTPException(422, "请填写直接登记的理由")
    unique_application(db, body, applicant_id=user.id)
    existing = find_course(db, body)
    if existing:
        raise HTTPException(409, f"课程重复，请核查课程 #{existing.id} 或恢复停用课程")
    row = create_course_row(db, body)
    audit(db, user, "course.create", "course", row.id, new=catalog_view(row), reason=body.reason)
    db.commit()
    return catalog_view(row)


@router.patch("/admin/courses/{course_id}")
def edit_course(course_id: int, body: CourseEdit, db: Session = Depends(get_db), user: User = Depends(admin_role)):
    check_fields(body, complete=True, require_evidence=False)
    if len(body.reason) < 2:
        raise HTTPException(422, "请说明变更理由")
    row = course_for_update(db, course_id, body.version)
    linked = any(db.scalar(select(model.id).where(model.course_id == row.id).limit(1))
                 for model in (Experience, SourceRecord, CourseApplication))
    if linked and (row.school != body.school or key(row.code) != key(body.code)):
        raise HTTPException(409, "课程已有历史关联，不能直接更改学校或课程编号")
    existing = find_course(db, body, exclude=row.id)
    if existing:
        raise HTTPException(409, f"课程信息与现有课程 #{existing.id} 重复")
    if body.name != row.name:
        db.execute(update(SourceRecord).where(SourceRecord.course_id == row.id, SourceRecord.school == row.school)
                   .values(course_name=body.name, updated_at=SourceRecord.updated_at))
    previous = catalog_view(row)
    for name, value in body.model_dump(exclude={"version", "reason"}).items():
        setattr(row, name, value)
    row.version += 1
    audit(db, user, "course.edit", "course", row.id, previous=previous, new=catalog_view(row), reason=body.reason)
    db.commit()
    return catalog_view(row)


@router.patch("/admin/courses/{course_id}/visibility")
def toggle_course(course_id: int, body: CourseToggle, db: Session = Depends(get_db), user: User = Depends(admin_role)):
    reason = body.reason.strip()
    if len(reason) < 2 or privacy_warnings(reason):
        raise HTTPException(422, "请填写启用或停用理由，且不要包含私人联系方式")
    row = course_for_update(db, course_id, body.version)
    if row.active == body.active:
        return catalog_view(row)
    if body.active and db.scalar(select(CourseApplication.id).where(
        CourseApplication.course_id == row.id, CourseApplication.applicant_id == user.id,
        CourseApplication.status == "approved",
    ).limit(1)):
        raise HTTPException(403, "不能恢复本人申请的课程。")
    if body.active and find_course(db, row, exclude=row.id):
        raise HTTPException(409, "目录中存在重复课程，请核查后再恢复")
    restoration = {}
    if body.active:
        from .services.course_verification import restore_auto_admission
        restoration = restore_auto_admission(db, row)
    previous = row.active
    row.active = body.active
    row.version += 1
    audit(db, user, "course.visibility", "course", row.id, previous=previous, new=row.active,
          reason=reason, **restoration)
    db.commit()
    return catalog_view(row)
