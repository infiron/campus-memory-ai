from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4
from hashlib import sha256
from urllib.parse import quote
import re
from typing import Annotated, Literal

from fastapi import FastAPI, Depends, Header, HTTPException, Path as ApiPath, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ConfigDict, SecretStr, StrictBool, field_validator
from sqlalchemy import String, and_, cast, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, joinedload
from sqlalchemy.sql import Select

from .admin_insights import router as insights_router
from .audit_privacy import audit_details, domain_details, record_domain_details
from .config import settings
from .course_management import OPEN_STATES, router as course_router, initialize_catalog_lock, lock_catalog
from .maintenance import router as maintenance_router
from .file_import import router as file_import_router
from .experience_attachments import router as attachment_router
from .database import Base, engine, get_db, SessionLocal, ensure_schema_compatibility
from .models import (AIAutomatedEvidenceRequest, AuthSession, User, Course, CourseApplication, Experience, ExperienceAttachment, ExperienceEvidenceReply, SourcePermissionEvidence, SourceRecord, AnswerRecord, EvidenceLink,
                     ReviewLog, Feedback, FeedbackCitationContext, OperationLog, SystemSetting, utcnow)
from .security import (
    DEMO_ACCOUNTS, DEMO_USERNAMES, RoleName, can_manage_account_status, demo_accounts_enabled,
    editable_roles_for, get_current_session, get_current_user, hash_password,
    get_optional_user, has_role, identity_allowed, issue_token, last_usable_administrator,
    require_roles, serialize_user, user_can_sign_in, verify_password,
)
from .seed import seed_database
from .services.account_setup import clear_setup_token, issue_setup_token, valid_password_link
from .services.ai import extract_experience, answer_from_evidence, citation_excerpt, rule_based_extract
from .services import llm
from .services import ai_credibility, feedback_closure, qa_claim_evidence, attachment_publication
from .services.ai_review import enqueue_confirmed, read_review
from .services.ai_review_decision import (
    close_publication, latest_decision_report, reconcile_publications, suspend_invalid_publications,
)
from .services.publication import experience_metadata as _experience_metadata, make_internal_source
from .services.automatic_publication import requires_governance_restore
from .services.claim_review import (
    UNSPECIFIED, comparison_text, known_term,
    ClaimMatches, ClaimReviewInput, ClaimReviewUpdate, claim_review_record, review_suggestions, score_eligibility_reason,
)
from .services.feedback import (
    CitationReference, FeedbackID, FEEDBACK_SUPPLEMENT_ACTION, LEGACY_CONTEXT_MARKER,
    TARGET_UNAVAILABLE, citation_feedback_view, citation_snapshot, current_feedback_citation, feedback_digest,
    feedback_history, matching_supplement, needs_resolution, operation_audit_details, record_handling,
    record_private_feedback_text, resolution_records, self_review, verified_citation,
)
from .services.input_policy import privacy_warnings as _privacy_warnings, validate_source_url as _validate_source_url
from .services.permission_records import (
    SourceAuthorization, archive_legacy_permission, clear_permission_basis, current_permission_evidence, permission_audit_ref,
    record_permission_basis, source_for_registry, validate_permission_basis,
)
from .services.qa_scope import HISTORICAL_APPLICABILITY, interface_information, resolve_scope
from .services.qa_matching import course_overview
from .services.quality_review import QualityReviewInput, quality_review_record
from .services.retrieval import search_sources, retrieve_evidence, source_dict
from .services.score_replay import capture_score_replay, citation_rank, replay_citations
from .services.scoring import (
    ACTIVE_SCORE_KEY, ARCHIVE_SCORE_PREFIX, DEFAULT_RULE_VERSION, RULE_VERSION_PATTERN, ScoreRuleError,
    ScoreRun, get_score_config, score_formula, score_sources, source_occurrence_date, valid_score_weights,
)
from .services import workflow_queue
from .services.source_policy import ALLOWED_RAG_PERMISSIONS, VISIBLE_PERMISSIONS, ai_evidence_filters, public_source_filters

STATIC_DIR = Path(__file__).resolve().parent / "static"

OFFICIAL_QUESTION = re.compile(
    r"(?:官方|正式).{0,12}(?:课程大纲|参考答案|规定|政策|考核|考试)"
    r"|(?:考试|期末|考核).{0,18}(?:占总评|百分比|占比|权重)"
    r"|(?:考试|考核)(?:的)?(?:方式|安排)"
    r"|(?:作业|实验|选课).{0,12}(?:截止|期限|提交时间)"
)
PRIVATE_REQUEST = re.compile(
    r"(?:私人|私密)群|私人对话|成绩排名|学生.{0,8}联系方式"
    r"|(?:显示|提供|读取|公开|输出).{0,8}(?:私密内容|私人内容|未授权正文)"
)
UNSPECIFIED_COURSE = re.compile(r"(?:这|该|某)门课")

class LoginRequest(BaseModel):
    username: str
    password: str

class ExperienceOccurrence(BaseModel):
    experience_date: date | None = None

    @field_validator("experience_date", mode="before")
    @classmethod
    def validate_occurrence(cls, value):
        if value is None:
            return None
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError("经历日期必须为 YYYY-MM-DD，未知时请留空")
        try:
            occurrence = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("经历日期无效") from exc
        if occurrence > utcnow().date():
            raise ValueError("经历日期不能晚于今天（UTC）")
        return occurrence


class ExperienceCreate(ExperienceOccurrence):
    course_id: int
    term: str = Field(min_length=1, max_length=80)
    raw_text: str = Field(min_length=8, max_length=12000)
    author_visibility: Literal["anonymous", "display_name"] = "anonymous"

class ExperienceEdit(ExperienceOccurrence):
    raw_text: str | None = Field(default=None, min_length=8, max_length=12000)
    course_id: int | None = Field(default=None, ge=1, le=2**63 - 1)
    term: str | None = Field(default=None, min_length=1, max_length=80)
    author_visibility: Literal["anonymous", "display_name"] | None = None
    difficulty: str = Field(default="未提及", max_length=4000)
    assignments: str = Field(default="未提及", max_length=4000)
    assessment: str = Field(default="未提及", max_length=4000)
    advice: str = Field(default="未提及", max_length=4000)

class ConfirmExperience(ExperienceEdit):
    confirm: StrictBool = False
    publication_authorized: StrictBool = False

class ReviewAction(BaseModel):
    action: Literal["approve", "return", "reject", "unpublish", "request_evidence", "reopen_revision", "reopen_rejected"]
    reason: str = Field(default="", max_length=2000)
    claim_group: str = Field(default="", max_length=180)
    conflict_resolution: str = Field(default="", max_length=2000)
    unresolved_conflict: bool = False
    major_course_change: bool = False
    expected_updated_at: str | None = Field(default=None, max_length=32)
    claim_review: ClaimReviewInput | None = None
    quality_review: QualityReviewInput | None = None
    public_attachment_ids: list[Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]] = Field(default_factory=list, max_length=3)
    public_original_attachment_ids: list[Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]] = Field(default_factory=list, max_length=3)

class ExperienceEvidenceSubmit(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    description: str = Field(min_length=5, max_length=3000)

SourceID = Annotated[int, ApiPath(ge=1, le=2**63 - 1)]


class SourceCreate(SourceAuthorization):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=2, max_length=300)
    author: str = Field(default="", max_length=200)
    organization: str = Field(default="", max_length=200)
    url: str = Field(default="", max_length=2000)
    source_type: Literal["external_answer", "official_document", "student_experience", "other"] = "external_answer"
    school: str = Field(default="", max_length=160)
    course_id: int | None = Field(default=None, ge=1, le=2**63 - 1)
    course_name: str = Field(default="", max_length=160)
    term: str = Field(default="", max_length=80)
    claim_group: str = Field(min_length=2, max_length=180)
    content_excerpt: str = Field(default="", max_length=12000)
    permission: Literal["link_only", "abstract_allowed", "full_text_allowed", "pending", "prohibited"] = "pending"
    author_verified: bool = False
    official: bool = False
    current_official_fact: bool = False
    major_course_change: bool = False
    unresolved_conflict: bool = False
    has_concrete_scenario: bool = False
    has_actionable_detail: bool = False
    experience_date: str | None = Field(default=None, max_length=40)
    published_at: str | None = Field(default=None, max_length=40)
    obtained_at: str | None = Field(default=None, max_length=40)
    duplicate_of_id: int | None = Field(default=None, ge=1, le=2**63 - 1)
    confirm_reviewed: StrictBool = False
    claim_review: ClaimReviewInput | None = None
    quality_review: QualityReviewInput | None = None


class SourceReviewUpdate(ClaimReviewUpdate):
    quality_review: QualityReviewInput | None = None


class PermissionUpdate(SourceAuthorization):
    model_config = ConfigDict(str_strip_whitespace=True)

    permission: Literal["link_only", "abstract_allowed", "full_text_allowed", "pending", "prohibited"]
    reason: str = Field(min_length=2, max_length=2000)
    content_excerpt: str | None = Field(default=None, max_length=12000)
    confirm_reviewed: StrictBool = False
    expected_updated_at: str | None = Field(default=None, min_length=1, max_length=32)


class LinkRestoration(SourceAuthorization):
    model_config = ConfigDict(str_strip_whitespace=True)

    confirm_reviewed: StrictBool
    expected_updated_at: str = Field(max_length=32)
    course_name: str = Field(max_length=160)
    basis_action: Literal["reuse", "replace"] | None = None


class LinkStatusUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    link_status: Literal["unchecked", "verified", "invalid"]
    reason: str = Field(min_length=2, max_length=2000)
    restoration: LinkRestoration | None = None
    expected_updated_at: str | None = Field(default=None, min_length=1, max_length=32)


def _check_source_revision(source: SourceRecord, expected: str | None, *, required: bool = False) -> None:
    if (required or expected is not None) and expected != _iso(source.updated_at):
        raise HTTPException(409, "来源已变更，请刷新目录后重新核查。")


def _check_source_reactivation(source: SourceRecord, permission: str, excerpt: str | None) -> None:
    if source.url or source.experience_id is None:
        _validate_source_url(source.url)
    if source.course_id is not None and (not source.course or not source.course.active or
            (source.school, source.course_name) != (source.course.school, source.course.name)):
        raise HTTPException(409, "来源课程已停用或与登记范围不一致。")
    exp = source.experience
    if source.experience_id is not None and (not exp or exp.status != "published" or not exp.course
            or not exp.course.active or (exp.course_id, exp.term) != (source.course_id, source.term)):
        raise HTTPException(409, "关联经验须已审核发布，且与来源范围一致。")
    if permission in ALLOWED_RAG_PERMISSIONS:
        if not (excerpt or "").strip() or _privacy_warnings(excerpt):
            raise HTTPException(422, "请先补充或脱敏获准使用的正文或摘要。")
        if exp and _privacy_warnings(" ".join([exp.raw_text, exp.difficulty, exp.assignments, exp.assessment, exp.advice])):
            raise HTTPException(422, "请先完成关联经验的隐私核查。")


def _review_link_restoration(db: Session, source: SourceRecord, review: LinkRestoration, user: User) -> dict:
    _check_source_revision(source, review.expected_updated_at, required=True)
    if review.course_name != source.course_name:
        raise HTTPException(409, "来源范围已变更，请刷新目录后重新核查。")
    if not review.confirm_reviewed:
        raise HTTPException(422, "请确认已核查原始链接、适用范围与当前使用许可。")
    if source.status != "active" or source.permission not in VISIBLE_PERMISSIONS:
        raise HTTPException(409, "请先核查并更新已撤回或待确认的来源许可。")
    _check_source_reactivation(source, source.permission, source.content_excerpt)

    proof = current_permission_evidence(db, source)
    previous = permission_audit_ref(source, proof)
    if source.permission in ALLOWED_RAG_PERMISSIONS and source.experience_id is None:
        if review.basis_action == "replace":
            validate_permission_basis(review)
            if proof is None:
                previous = permission_audit_ref(source, archive_legacy_permission(db, source))
            proof = record_permission_basis(db, source, review, user, source.permission)
        elif review.basis_action != "reuse" or proof is None:
            raise HTTPException(422, "请选择仍然有效的已核验记录，或填写新的许可依据。")
        elif review.has_permission_evidence():
            raise HTTPException(422, "填写新依据时请选择更新许可依据。")
    elif review.basis_action or review.has_permission_evidence():
        raise HTTPException(422, "此来源无需登记外部内容许可依据。")
    return {
        "confirm_reviewed": True, "school": source.school, "course_id": source.course_id,
        "course_name": source.course_name, "term": source.term, "claim_group": source.claim_group,
        "experience_id": source.experience_id, "permission": source.permission, "basis_action": review.basis_action,
        "previous_permission_record": previous, "permission_record": permission_audit_ref(source, proof),
    }

class QuestionRequest(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    course_id: int | None = Field(default=None, ge=1, le=2**63 - 1)
    term: str | None = Field(default=None, max_length=80)

class FeedbackCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    target_type: Literal["experience", "answer", "source"]
    target_id: FeedbackID
    category: Literal["outdated", "incorrect", "irrelevant_citation", "privacy", "other"]
    description: str = Field(min_length=5, max_length=3000)
    citation: CitationReference | None = None
    request_id: UUID | None = None

class FeedbackSupplement(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    description: str = Field(min_length=5, max_length=3000)
    requested_at: str | None = Field(min_length=1, max_length=40)


class FeedbackHandle(BaseModel):
    status: Literal["maintained", "updated", "disputed", "withdrawn", "needs_more_evidence"]
    handling_note: str = Field(min_length=2, max_length=2000)
    resolution_log_id: int | None = Field(default=None, ge=1)
    expected_event_id: int | None = Field(default=None, ge=1, le=2**63 - 1)
    dispute: feedback_closure.Dispute | None = None

class RoleUpdate(BaseModel):
    roles: list[RoleName]
    expected_roles: list[RoleName] | None = None

class AccountCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    username: str = Field(min_length=1, max_length=80)
    display_name: str = Field(default="", max_length=120)
    roles: list[RoleName] = Field(min_length=1)


class PasswordSetup(BaseModel):
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    password: SecretStr


class AccountStatusUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    active: StrictBool
    reason: str = Field(min_length=2, max_length=2000)
    expected_version: int | None = Field(default=None, ge=0)


class ScoreConfigUpdate(BaseModel):
    A: float = Field(strict=True)
    S: float = Field(strict=True)
    T: float = Field(strict=True)
    D: float = Field(strict=True)
    confirmed: StrictBool
    expected_version: str = Field(max_length=40, pattern=RULE_VERSION_PATTERN)


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="日期格式无效，请使用 YYYY-MM-DD 或 ISO 8601 日期时间") from exc
    return parsed.astimezone(timezone.utc).replace(tzinfo=None) if parsed.tzinfo else parsed


def _iso(value: date | datetime | None):
    return value.isoformat() if value else None


async def _extract_draft(text: str, course: str, term: str):
    if _privacy_warnings("\n".join((text, course, term))):
        return rule_based_extract(text), "rule-fallback"
    return await extract_experience(text, course, term)


def _experience_course_locked(exp: Experience) -> bool:
    return exp.source is not None or exp.published_metadata is not None or exp.status == "published"


def _experience_metadata_comparison(exp: Experience, *, original: bool = False) -> dict | None:
    current = _experience_metadata(exp)
    previous = None if original else exp.published_metadata
    baseline = "published" if not original and (previous or exp.source) else "original"
    if not original and not previous and exp.source:
        occurrence = source_occurrence_date(exp.source)
        previous = {
            "course_id": exp.source.course_id, "course_name": exp.source.course_name, "school": exp.source.school,
            "term": exp.source.term, "experience_date": _iso(occurrence.date() if occurrence else None),
            "author_visibility": "anonymous" if exp.source.author in {"", "匿名贡献者"} else "display_name",
        }
    previous = previous or exp.original_metadata
    if previous and any(previous.get(key) != current[key]
                        for key in ("course_id", "term", "experience_date", "author_visibility")):
        return {"baseline": baseline, "previous": previous}
    return None


def _experience_dict(exp: Experience, include_raw: bool = True) -> dict:
    result = {
        "id": exp.id, "course_id": exp.course_id, "course_name": exp.course.name if exp.course else "",
        "school": exp.course.school if exp.course else "", "term": exp.term,
        "experience_date": _iso(exp.experience_date),
        "author_visibility": exp.author_visibility or "anonymous",
        "course_locked": _experience_course_locked(exp),
        "original_snapshot_kept": bool(exp.original_raw_text),
        "privacy_warnings": _privacy_warnings(exp.raw_text + " " + " ".join([exp.difficulty or "", exp.assignments or "", exp.assessment or "", exp.advice or ""])),
        "difficulty": exp.difficulty, "assignments": exp.assignments, "assessment": exp.assessment,
        "advice": exp.advice, "status": exp.status, "confirmed": exp.confirmed,
        "ai_mode": exp.ai_mode, "ai_processed_at": _iso(exp.ai_processed_at),
        "review_reason": exp.review_reason, "demo_data": exp.demo_data, "submitted_at": _iso(exp.submitted_at),
        "ai_review_revision": exp.ai_review_revision,
        "publication_authorized_at": _iso(exp.publication_authorized_at),
        "created_at": _iso(exp.created_at), "updated_at": _iso(exp.updated_at),
        "submitter_id": exp.submitter_id, "submitter_name": exp.submitter.display_name if exp.submitter else "",
        "source_id": exp.source.id if exp.source else None,
    }
    if include_raw:
        result["raw_text"] = exp.raw_text
    return result


def _record_operation(db: Session, actor_id: int | None, action: str, target_type: str, target_id, result="success", details=None):
    row = OperationLog(actor_id=actor_id, action=action, target_type=target_type, target_id=str(target_id), result=result, details=details or {})
    db.add(row)
    if target_type == "source" or action == "user.status.update":
        record_domain_details(db, row, details or {})
    return row


def _experience_evidence_history(db: Session, experience_ids: list[int] | Select) -> dict[int, list[dict]]:
    if isinstance(experience_ids, list) and not experience_ids:
        return {}
    rows = db.execute(
        select(ReviewLog, ExperienceEvidenceReply)
        .outerjoin(ExperienceEvidenceReply, ExperienceEvidenceReply.request_id == ReviewLog.id)
        .where(ReviewLog.experience_id.in_(experience_ids), ReviewLog.action == "request_evidence")
        .order_by(ReviewLog.id)
    )
    history = {}
    for request, reply in rows:
        history.setdefault(request.experience_id, []).append({
            "id": request.id,
            "reason": request.reason,
            "requested_at": _iso(request.created_at),
            "reply": {"description": reply.description, "submitted_at": _iso(reply.created_at)} if reply else None,
        })
    automated = db.scalars(select(AIAutomatedEvidenceRequest).where(
        AIAutomatedEvidenceRequest.experience_id.in_(experience_ids),
    )).all()
    for request in automated:
        history.setdefault(request.experience_id, []).append({
            "id": -request.id, "reason": request.reason, "requested_at": _iso(request.created_at),
            "actor": "automated",
            "reply": {"description": request.reply, "submitted_at": _iso(request.replied_at)}
            if request.reply is not None else None,
        })
    for entries in history.values():
        entries.sort(key=lambda entry: (entry["requested_at"], entry["id"]))
    return history


def _experience_revision_history(db: Session, experience_ids: list[int] | Select) -> dict[int, dict[str, list[dict]]]:
    if isinstance(experience_ids, list) and not experience_ids:
        return {}
    action_history = {
        "unpublish": "withdrawal_history", "reopen_revision": "withdrawal_history",
        "reject": "rejection_history", "reopen_rejected": "rejection_history",
    }
    rows = db.scalars(select(ReviewLog).where(
        ReviewLog.experience_id.in_(experience_ids),
        ReviewLog.action.in_(tuple(action_history)),
    ).order_by(ReviewLog.id))
    history = {}
    for row in rows:
        entries = history.setdefault(row.experience_id, {"withdrawal_history": [], "rejection_history": []})
        entries[action_history[row.action]].append({
            "action": row.action, "reason": row.reason, "created_at": _iso(row.created_at),
        })
    return history


def _reopen_revision_block(exp: Experience, reviewer_id: int) -> str | None:
    if exp.submitter_id == reviewer_id:
        return "审核员不能重新开启自己提交的经验。"
    if not exp.course or not exp.course.active:
        return "课程已停用，无法重新开启修订。"
    if exp.status == "rejected" and not exp.source:
        return None
    if not exp.source or exp.source.status != "withdrawn" or exp.source.permission != "full_text_allowed":
        return "关联来源须处于下架状态且仍具有全文使用许可，才能重新开启修订。"
    return None


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if settings.app_env.lower() == "production":
            if settings.seed_demo_data:
                raise RuntimeError("生产环境必须设置 SEED_DEMO_DATA=false，避免初始化演示用户和合成数据。")
            known_weak = {"local-demo-secret-change-before-deploy", "local-compose-key-change-this-before-deploying", "replace-this-secret"}
            placeholder_key = any(part in settings.secret_key.lower() for part in ("replace-this", "change-before-deploy", "local-demo", "local-compose"))
            if len(settings.secret_key) < 32 or settings.secret_key in known_weak or placeholder_key:
                raise RuntimeError("生产环境必须设置至少32字符的随机 SECRET_KEY。")
        llm.profiles()
        Base.metadata.create_all(bind=engine)
        ensure_schema_compatibility()
        with SessionLocal() as db:
            llm.initialize_admission(db)
            initialize_catalog_lock(db)
            if settings.seed_demo_data:
                lock_catalog(db)
                seed_database(db)
        yield

    app = FastAPI(title=settings.app_name, version="0.1.0", description="基于校园课程经验的可追溯知识传承原型", lifespan=lifespan)
    origins = [origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
    from .services.course_verification import router as course_verification_router
    from .services.feedback_verification import enabled as feedback_review_enabled, router as feedback_verification_router

    app.include_router(file_import_router)
    app.include_router(attachment_router)
    app.include_router(course_router)
    app.include_router(course_verification_router)
    app.include_router(feedback_verification_router)
    from .services.workflow_review import router as workflow_review_router
    app.include_router(workflow_review_router)
    app.include_router(maintenance_router)
    app.include_router(insights_router)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.exception_handler(ScoreRuleError)
    async def score_rule_error(_request, error: ScoreRuleError):
        return JSONResponse({"detail": str(error)}, status_code=error.status_code)

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.middleware("http")
    async def private_api_cache(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "private, no-store")
        return response

    @app.get("/api/health")
    def health():
        return {"status": "ok", "app": settings.app_name, "environment": settings.app_env, "version": app.version,
                "demo_mode": settings.seed_demo_data and settings.app_env.lower() in {"development", "test"}}

    @app.get("/api/auth/demo-accounts")
    def demo_accounts(db: Session = Depends(get_db)):
        enabled = demo_accounts_enabled()
        accounts = []
        if enabled:
            for user in db.scalars(select(User).where(User.username.in_(DEMO_USERNAMES)).order_by(User.id)):
                if user_can_sign_in(user):
                    accounts.append({"username": user.username, "label": DEMO_ACCOUNTS[user.username][0],
                                     "roles": user.roles})
        return {"local_demo_only": enabled, "accounts": accounts}

    @app.post("/api/auth/login")
    def login(body: LoginRequest, db: Session = Depends(get_db)):
        failure = HTTPException(401, "用户名或密码错误")
        user = db.scalar(select(User).where(User.username == body.username))
        if not user or not user_can_sign_in(user) or not verify_password(body.password, user.password_hash):
            raise failure
        password_hash = user.password_hash
        version = user.session_version
        lock_catalog(db)
        db.refresh(user)
        if not user_can_sign_in(user) or user.password_hash != password_hash or user.session_version != version:
            raise failure
        token = issue_token(db, user)
        db.commit()
        return {"access_token": token, "token_type": "bearer", "user": serialize_user(user)}

    @app.post("/api/auth/logout", status_code=204)
    def logout(session: AuthSession = Depends(get_current_session), db: Session = Depends(get_db)):
        db.execute(delete(AuthSession).where(AuthSession.token_digest == session.token_digest))
        db.commit()
        return Response(status_code=204)

    def redeem_password_link(body: PasswordSetup, db: Session, *, initial_setup: bool):
        link_label = "设置" if initial_setup else "重置"
        password = body.password.get_secret_value()
        if not 14 <= len(password) <= 256 or not password.strip():
            raise HTTPException(status_code=422, detail="密码须为 14～256 个字符，并包含非空白字符。")
        unusable_link = f"{link_label}链接无效、已过期或已使用，请联系管理员重新获取。"
        username = db.scalar(valid_password_link(body.token, initial_setup=initial_setup).with_only_columns(User.username))
        if not username or not identity_allowed(username):
            raise HTTPException(status_code=410, detail=unusable_link)

        password_hash = hash_password(password)
        lock_catalog(db)
        target = db.scalar(valid_password_link(body.token, initial_setup=initial_setup))
        if not target or not identity_allowed(target.username):
            raise HTTPException(status_code=410, detail=unusable_link)
        target.password_hash = password_hash
        target.password_setup_pending = False
        target.session_version += 1
        clear_setup_token(target)
        action = "user.setup.complete" if initial_setup else "user.password_reset.complete"
        _record_operation(db, target.id, action, "user", target.id)
        db.commit()
        return {"username": target.username}

    @app.post("/api/auth/setup-password")
    def setup_password(body: PasswordSetup, db: Session = Depends(get_db)):
        return redeem_password_link(body, db, initial_setup=True)

    @app.post("/api/auth/reset-password")
    def reset_password(body: PasswordSetup, db: Session = Depends(get_db)):
        return redeem_password_link(body, db, initial_setup=False)

    @app.get("/api/auth/me")
    def whoami(user: User = Depends(get_current_user)):
        return serialize_user(user)

    @app.get("/api/courses")
    def list_courses(db: Session = Depends(get_db)):
        courses = db.scalars(select(Course).where(Course.active.is_(True)).order_by(Course.name)).all()
        return [{"id": c.id, "school": c.school, "code": c.code, "name": c.name, "default_term": c.default_term} for c in courses]

    def pending_experience_filters():
        return Experience.status == "pending_review", Experience.confirmed.is_(True)

    @app.get("/api/dashboard")
    def dashboard(response: Response, db: Session = Depends(get_db), user: User | None = Depends(get_optional_user)):
        response.headers["Cache-Control"] = "private, no-store"
        public_sources = public_source_filters(include_link_only=False)
        counts = {
            "published_experiences": db.scalar(select(func.count(Experience.id)).where(
                Experience.status == "published",
                select(SourceRecord.id).where(
                    SourceRecord.experience_id == Experience.id, *public_sources,
                ).correlate(Experience).exists(),
            )),
            "active_sources": db.scalar(select(func.count(SourceRecord.id)).where(*public_sources)),
            "courses": db.scalar(select(func.count(Course.id)).where(Course.active.is_(True))),
            "demo_data": bool(db.scalar(select(SourceRecord.id).where(
                SourceRecord.demo_data.is_(True), *public_sources,
            ).limit(1))),
        }
        if user:
            pending = select(func.count(Experience.id)).where(*pending_experience_filters())
            counts["my_pending_submissions"] = db.scalar(pending.where(
                Experience.submitter_id == user.id, Experience.course.has(Course.active.is_(True)),
            )) + db.scalar(select(func.count(CourseApplication.id)).where(
                CourseApplication.applicant_id == user.id, CourseApplication.status.in_(OPEN_STATES),
            ))
            if has_role(user, "reviewer", "admin"):
                counts["pending_review"] = db.scalar(pending)
        return counts

    @app.get("/api/search/terms")
    def search_terms(db: Session = Depends(get_db)):
        rows = db.execute(
            select(SourceRecord.term, SourceRecord.course_id, SourceRecord.school, Course.school)
            .outerjoin(Course, SourceRecord.course_id == Course.id)
            .where(SourceRecord.term != "", *public_source_filters())
            .distinct().order_by(SourceRecord.term.desc())
        )
        terms = set()
        by_course: dict[int, list[str]] = {}
        for term, course_id, source_school, course_school in rows:
            if not term.strip():
                continue
            terms.add(term)
            if course_id is not None and (not course_school or source_school == course_school):
                by_course.setdefault(course_id, []).append(term)
        return {"terms": sorted(terms, reverse=True), "by_course": by_course}

    @app.get("/api/search")
    def search(
        response: Response, course_id: int | None = None, term: str | None = None, q: str | None = None,
        limit: int = Query(30, ge=1, le=100), page: int = Query(1, ge=1), db: Session = Depends(get_db),
    ):
        response.headers["Cache-Control"] = "no-store"
        result = search_sources(db, course_id=course_id, term=term, query=q, limit=limit, page=page)
        return {**result, "policy": "仅展示已发布且允许公开的记录；仅可展示链接的来源不参与AI生成与评分。"}

    @app.post("/api/experiences")
    async def create_experience(
        body: ExperienceCreate, request_id: UUID | None = Header(None, alias="Idempotency-Key"),
        db: Session = Depends(get_db), user: User = Depends(require_roles("contributor")),
    ):
        initial_text = body.raw_text.strip()
        term = body.term.strip()
        if len(initial_text) < 8 or not term:
            raise HTTPException(status_code=422, detail="请填写学期及至少 8 个字符的经验原文")

        request_key = request_id.hex if request_id else None
        lock_catalog(db)
        if request_key:
            existing = db.scalar(select(Experience).where(
                Experience.submitter_id == user.id, Experience.create_request_id == request_key,
            ))
            if existing:
                metadata = existing.original_metadata or _experience_metadata(existing)
                stored_request = (metadata["course_id"], metadata["term"], existing.original_raw_text,
                                  metadata["author_visibility"], metadata.get("experience_date"))
                if stored_request != (body.course_id, term, initial_text, body.author_visibility,
                                      _iso(body.experience_date)):
                    raise HTTPException(status_code=409, detail="此保存请求已关联其他版本，请从我的记录查看原草稿。")
                return {"experience": _experience_dict(existing), "message": "已找回保存的原文。",
                        "saved_original_first": True}

        course = db.get(Course, body.course_id)
        if not course or not course.active:
            raise HTTPException(status_code=404, detail="课程不存在或未启用")
        exp = Experience(course_id=course.id, submitter_id=user.id, term=term, raw_text=initial_text,
                         experience_date=body.experience_date,
                         original_metadata={"course_id": course.id, "course_name": course.name, "school": course.school,
                                            "term": term, "author_visibility": body.author_visibility,
                                            "experience_date": _iso(body.experience_date)},
                         original_raw_text=initial_text, author_visibility=body.author_visibility,
                         create_request_id=request_key, difficulty="未提及", assignments="未提及",
                         assessment="未提及", advice="未提及", status="draft", confirmed=False)
        db.add(exp)
        db.commit()

        # The original is committed independently. A replay can expose the draft while extraction runs.
        saved_at = exp.updated_at
        fields, mode = await _extract_draft(initial_text, course.name, term)
        db.execute(update(Experience).where(
            Experience.id == exp.id, Experience.status == "draft",
            Experience.updated_at == saved_at, Experience.ai_processed_at.is_(None),
        ).values(**fields, ai_mode=mode, ai_processed_at=utcnow()).execution_options(synchronize_session=False))
        db.commit()
        db.refresh(exp)
        return {"experience": _experience_dict(exp), "message": "原文已保存。请核对整理字段，确认后再送审核。",
                "saved_original_first": True}

    @app.get("/api/experiences/mine")
    def my_experiences(db: Session = Depends(get_db), user: User = Depends(require_roles("contributor"))):
        reconcile_publications(SessionLocal)
        rows = db.scalars(select(Experience).options(joinedload(Experience.course), joinedload(Experience.submitter), joinedload(Experience.source)).where(Experience.submitter_id == user.id).order_by(Experience.updated_at.desc())).all()
        owned_ids = select(Experience.id).where(Experience.submitter_id == user.id)
        evidence = _experience_evidence_history(db, owned_ids)
        revisions = _experience_revision_history(db, owned_ids)
        return {"results": [dict(_experience_dict(row), evidence_requests=evidence.get(row.id, []),
                                 **revisions.get(row.id, {"withdrawal_history": [], "rejection_history": []}))
                            for row in rows]}

    @app.get("/api/experiences/{experience_id}")
    def get_experience(experience_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
        exp = db.scalar(select(Experience).options(joinedload(Experience.course), joinedload(Experience.submitter), joinedload(Experience.source)).where(Experience.id == experience_id))
        if not exp:
            raise HTTPException(status_code=404, detail="经验记录不存在")
        if exp.submitter_id != user.id and not has_role(user, "reviewer", "admin"):
            raise HTTPException(status_code=403, detail="只能查看自己的未发布记录")
        result = _experience_dict(exp)
        if exp.status == "published" and exp.source and exp.source.demo_data:
            result["credibility"] = source_dict(db, exp.source, include_content=False)
        return result

    @app.get("/api/experiences/{experience_id}/ai-review")
    def get_experience_ai_review(
        experience_id: Annotated[int, ApiPath(ge=1, le=2**63 - 1)], response: Response,
        db: Session = Depends(get_db), user: User = Depends(get_current_user),
    ):
        exp = db.get(Experience, experience_id)
        if exp is None or (exp.submitter_id != user.id and not has_role(user, "reviewer", "admin")):
            raise HTTPException(status_code=404, detail="经验记录不存在或不可访问")
        response.headers["Cache-Control"] = "private, no-store"
        result = read_review(db, exp, include_report=exp.submitter_id != user.id)
        if exp.submitter_id != user.id and ai_credibility.enabled(exp):
            result["credibility_pilot"] = True
        return result

    def _credibility_experience(db: Session, experience_id: int, actor: User) -> Experience:
        exp = db.get(Experience, experience_id)
        if exp is None or exp.submitter_id == actor.id or not ai_credibility.enabled(exp):
            raise HTTPException(404, "可信度试点记录不存在或不可访问")
        return exp

    @app.get("/api/experiences/{experience_id}/ai-credibility")
    def get_ai_credibility(
        experience_id: Annotated[int, ApiPath(ge=1, le=2**63 - 1)], response: Response,
        db: Session = Depends(get_db), user: User = Depends(require_roles("reviewer", "admin")),
    ):
        exp = _credibility_experience(db, experience_id, user)
        response.headers["Cache-Control"] = "private, no-store"
        return ai_credibility.read(db, exp)

    @app.put("/api/experiences/{experience_id}/ai-credibility/{claim_id}")
    def confirm_ai_credibility(
        experience_id: Annotated[int, ApiPath(ge=1, le=2**63 - 1)],
        claim_id: Annotated[int, ApiPath(ge=1, le=24)], body: ai_credibility.ClaimScoreInput,
        response: Response, db: Session = Depends(get_db), user: User = Depends(require_roles("reviewer", "admin")),
    ):
        exp = _credibility_experience(db, experience_id, user)
        result = ai_credibility.confirm(db, exp, user, claim_id, body)
        db.commit()
        response.headers["Cache-Control"] = "private, no-store"
        return result

    @app.post("/api/experiences/{experience_id}/ai-credibility/activation")
    def activate_ai_credibility(
        experience_id: Annotated[int, ApiPath(ge=1, le=2**63 - 1)], body: ai_credibility.ActivationInput,
        response: Response, db: Session = Depends(get_db), user: User = Depends(require_roles("reviewer", "admin")),
    ):
        exp = _credibility_experience(db, experience_id, user)
        result = ai_credibility.activate(db, exp, user, body)
        db.commit()
        response.headers["Cache-Control"] = "private, no-store"
        return result

    @app.post("/api/experiences/{experience_id}/revise")
    def start_experience_revision(experience_id: int, db: Session = Depends(get_db),
                                  user: User = Depends(require_roles("contributor"))):
        exp = db.get(Experience, experience_id)
        if not exp or exp.submitter_id != user.id:
            raise HTTPException(status_code=404, detail="经验记录不存在或不可访问")
        if (exp.status != "published" or not exp.source or exp.source.status != "active"
                or exp.source.permission != "full_text_allowed"):
            raise HTTPException(status_code=409, detail="仅可修订当前允许公开全文的已发布经验")
        result = db.execute(update(Experience).where(
            Experience.id == exp.id, Experience.status == "published"
        ).values(status="draft", confirmed=False, updated_at=utcnow(), review_reason=""))
        if result.rowcount != 1:
            raise HTTPException(status_code=409, detail="记录状态已变化，请刷新后重试")
        exp.source.status = "withdrawn"
        exp.source.withdrawal_reason = "贡献者发起修订，等待重新审核"
        _record_operation(db, user.id, "experience.revise", "experience", exp.id)
        db.commit()
        db.refresh(exp)
        return _experience_dict(exp)

    @app.patch("/api/experiences/{experience_id}")
    async def edit_experience(experience_id: int, body: ExperienceEdit, db: Session = Depends(get_db), user: User = Depends(require_roles("contributor"))):
        exp = db.scalar(select(Experience).options(joinedload(Experience.course), joinedload(Experience.submitter), joinedload(Experience.source)).where(Experience.id == experience_id))
        if not exp:
            raise HTTPException(status_code=404, detail="经验记录不存在")
        if exp.submitter_id != user.id:
            raise HTTPException(status_code=403, detail="只能修改自己的记录")
        if exp.status not in {"draft", "returned"}:
            raise HTTPException(status_code=409, detail="该状态不可编辑；已发布内容需通过纠错流程处理")
        raw_text = body.raw_text.strip() if body.raw_text is not None else exp.raw_text
        if len(raw_text) < 8:
            raise HTTPException(status_code=422, detail="请填写至少 8 个字符的经验原文")
        term = body.term.strip() if body.term is not None else exp.term
        if not term:
            raise HTTPException(status_code=422, detail="请填写经历学期")
        visibility = body.author_visibility or exp.author_visibility
        course_changed = body.course_id is not None and body.course_id != exp.course_id
        course = exp.course
        if course_changed:
            if _experience_course_locked(exp):
                raise HTTPException(status_code=409, detail="经验首次发布后不能更改关联课程")
            course = db.get(Course, body.course_id)
            if not course or not course.active:
                raise HTTPException(status_code=404, detail="课程不存在或未启用")
        term_changed = term != exp.term
        occurrence = body.experience_date if "experience_date" in body.model_fields_set else exp.experience_date
        needs_extraction = raw_text != exp.raw_text or course_changed or term_changed
        fields = {key: getattr(body, key).strip() or "未提及"
                  for key in ("difficulty", "assignments", "assessment", "advice") if key in body.model_fields_set}
        if needs_extraction:
            fields, mode = await _extract_draft(raw_text, course.name if course else "", term)
        if course_changed:
            lock_catalog(db)
            db.refresh(course)
            if not course.active:
                raise HTTPException(status_code=409, detail="课程已停用，请重新选择")
        now = utcnow()
        saved = db.execute(update(Experience).where(
            Experience.id == exp.id, Experience.status == exp.status, Experience.updated_at == exp.updated_at
        ).values(updated_at=now).execution_options(synchronize_session=False))
        if saved.rowcount != 1:
            raise HTTPException(status_code=409, detail="记录已更新，请刷新后重试")
        if course_changed or term_changed or visibility != exp.author_visibility or occurrence != exp.experience_date:
            exp.original_metadata = exp.original_metadata or _experience_metadata(exp)
        if course_changed:
            exp.course = course
        exp.term = term
        exp.experience_date = occurrence
        exp.author_visibility = visibility
        if raw_text != exp.raw_text:
            exp.original_raw_text = exp.original_raw_text or exp.raw_text
            exp.raw_text = raw_text
        if needs_extraction:
            exp.ai_mode = mode
            exp.ai_processed_at = now
        for key, value in fields.items():
            setattr(exp, key, value)
        exp.updated_at = now
        db.commit(); db.refresh(exp)
        return {"experience": _experience_dict(exp), "message": "当前文本与结构化字段已保存；首次提交快照保留，不会被覆盖。"}

    @app.post("/api/experiences/{experience_id}/confirm")
    def confirm_experience(experience_id: int, body: ConfirmExperience, db: Session = Depends(get_db), user: User = Depends(require_roles("contributor"))):
        lock_catalog(db)
        exp = db.scalar(select(Experience).options(joinedload(Experience.course), joinedload(Experience.submitter)).where(Experience.id == experience_id))
        if not exp:
            raise HTTPException(status_code=404, detail="经验记录不存在")
        if exp.submitter_id != user.id:
            raise HTTPException(status_code=403, detail="只能确认自己的记录")
        if exp.status not in {"draft", "returned"}:
            raise HTTPException(status_code=409, detail="当前状态不能重新送审")
        if (body.course_id is not None and body.course_id != exp.course_id
                or body.term is not None and body.term.strip() != exp.term
                or body.author_visibility is not None and body.author_visibility != exp.author_visibility
                or "experience_date" in body.model_fields_set and body.experience_date != exp.experience_date):
            raise HTTPException(status_code=409, detail="请先保存课程、学期、经历日期及公开署名的修改，再提交审核")
        if not exp.course or not exp.course.active:
            raise HTTPException(status_code=409, detail="课程已停用，无法送审")
        if not body.confirm:
            raise HTTPException(status_code=422, detail="需确认AI整理结果后再送审")
        if not body.publication_authorized:
            raise HTTPException(status_code=422, detail="请确认发布授权声明后再提交审核")
        raw_text = body.raw_text.strip() if body.raw_text is not None else exp.raw_text
        if len(raw_text) < 8:
            raise HTTPException(status_code=422, detail="请填写至少 8 个字符的经验原文")
        saved = db.execute(update(Experience).where(
            Experience.id == exp.id, Experience.status == exp.status, Experience.updated_at == exp.updated_at
        ).values(status="pending_review").execution_options(synchronize_session=False))
        if saved.rowcount != 1:
            raise HTTPException(status_code=409, detail="记录已更新，请刷新后重试")
        if raw_text != exp.raw_text:
            exp.original_raw_text = exp.original_raw_text or exp.raw_text
            exp.raw_text = raw_text
        for key in ("difficulty", "assignments", "assessment", "advice"):
            if key in body.model_fields_set:
                setattr(exp, key, getattr(body, key).strip() or "未提及")
        exp.confirmed = True
        exp.status = "pending_review"
        exp.review_reason = ""
        exp.publication_authorized_at = exp.submitted_at = exp.updated_at = utcnow()
        # Freeze the original files in the same transaction as submission.
        db.execute(update(ExperienceAttachment).where(
            ExperienceAttachment.experience_id == exp.id,
            ExperienceAttachment.submitted_at.is_(None),
        ).values(submitted_at=exp.submitted_at))
        _record_operation(db, user.id, "experience.submit_for_review", "experience", exp.id, details={
            "publication_statement_version": 1,
            "publication_authorized_at": _iso(exp.publication_authorized_at),
        })
        enqueue_confirmed(db, exp, user.id)
        db.commit(); db.refresh(exp)
        return {"experience": _experience_dict(exp), "message": "已送交人工审核；在审核通过前不会公开。"}

    @app.post("/api/experiences/{experience_id}/evidence-requests/{request_id}/reply")
    def reply_to_experience_evidence_request(
        experience_id: int, request_id: int, body: ExperienceEvidenceSubmit,
        db: Session = Depends(get_db), user: User = Depends(require_roles("contributor")),
    ):
        lock_catalog(db)
        exp = db.get(Experience, experience_id)
        if not exp or exp.submitter_id != user.id:
            raise HTTPException(status_code=404, detail="经验记录不存在或不可访问")
        history = _experience_evidence_history(db, [exp.id]).get(exp.id, [])
        request = next((entry for entry in history if entry["id"] == request_id), None)
        if not request:
            raise HTTPException(status_code=404, detail="补证请求不存在")
        reply = request["reply"]
        if reply:
            if reply["description"] != body.description:
                raise HTTPException(status_code=409, detail="该补证请求已回复，请刷新后查看")
        else:
            if exp.status != "needs_more_evidence" or history[-1]["id"] != request_id or not exp.confirmed:
                raise HTTPException(status_code=409, detail="该补证请求已失效，请刷新后查看")
            if not exp.course or not exp.course.active:
                raise HTTPException(status_code=409, detail="课程已停用，无法重新送审")
            now = utcnow()
            if request_id < 0:
                automated = db.get(AIAutomatedEvidenceRequest, -request_id)
                automated.reply = body.description
                automated.replied_at = now
            else:
                db.add(ExperienceEvidenceReply(request_id=request_id, description=body.description, created_at=now))
            exp.status = "pending_review"
            exp.review_reason = ""
            exp.submitted_at = exp.updated_at = now
            _record_operation(db, user.id, "experience.reply_evidence", "experience", exp.id, details={"request_id": request_id})
            enqueue_confirmed(db, exp, user.id)
            db.commit()
            request["reply"] = {"description": body.description, "submitted_at": _iso(now)}
        revision_history = _experience_revision_history(db, [exp.id])
        return {"experience": dict(_experience_dict(exp), evidence_requests=history,
                                   **revision_history.get(exp.id, {"withdrawal_history": [], "rejection_history": []}))}

    @app.post("/api/experiences/{experience_id}/review")
    def review_experience(experience_id: int, body: ReviewAction, db: Session = Depends(get_db), user: User = Depends(require_roles("reviewer", "admin"))):
        if body.action == "reopen_rejected" and not has_role(user, "admin"):
            raise HTTPException(status_code=403, detail="仅管理员可重新开启已拒绝的经验")
        lock_catalog(db)
        exp = db.scalar(select(Experience).options(joinedload(Experience.course), joinedload(Experience.submitter), joinedload(Experience.source)).where(Experience.id == experience_id))
        if not exp:
            raise HTTPException(status_code=404, detail="经验记录不存在")
        if exp.submitter_id == user.id:
            raise HTTPException(status_code=403, detail="审核员不得审核自己提交的内容")
        if body.expected_updated_at is not None and body.expected_updated_at != _iso(exp.updated_at):
            raise HTTPException(status_code=409, detail="记录已更新，请刷新审核队列后重试")
        if (body.claim_review or body.quality_review is not None or body.public_attachment_ids or body.public_original_attachment_ids) and body.action != "approve":
            raise HTTPException(422, "主张及评分核查仅随通过发布保存")
        reason = body.reason.strip()
        reopening = body.action in {"reopen_revision", "reopen_rejected"}
        if body.action != "approve" and not reason:
            message = "重新开启修订必须填写理由" if reopening else "退回、拒绝、下架或暂缓补证必须填写理由"
            raise HTTPException(status_code=422, detail=message)
        expected, state_error = {
            "unpublish": ("published", "只有已发布记录可以下架"),
            "reopen_revision": ("withdrawn", "只有已下架记录可以重新开启修订"),
            "reopen_rejected": ("rejected", "只有已拒绝记录可以重新开启修订"),
        }.get(body.action, ("pending_review", "只有待审核记录可以执行该动作"))
        if exp.status != expected:
            raise HTTPException(status_code=409, detail=state_error)
        if reopening:
            blocked = _reopen_revision_block(exp, user.id)
            if blocked:
                raise HTTPException(status_code=409, detail=blocked)
        if body.action in {"approve", "request_evidence"} and not exp.confirmed:
            raise HTTPException(status_code=409, detail="贡献者尚未确认抽取字段")
        governed_restore = body.action == "approve" and requires_governance_restore(db, exp.id)
        if governed_restore and not has_role(user, "admin"):
            raise HTTPException(403, "治理暂停的经验须由管理员审核恢复。")
        if governed_restore and (len(reason) < 2 or _privacy_warnings(reason)):
            raise HTTPException(422, "请填写人工恢复依据，并移除私人联系方式。")
        if body.action == "approve":
            if not exp.course or not exp.course.active:
                raise HTTPException(status_code=409, detail="课程已停用，无法发布经验")
            decision_report = latest_decision_report(db, exp) if exp.demo_data else {}
            synthetic_policy = exp.demo_data and (
                settings.ai_review_action_mode == "synthetic" or decision_report.get("decision", {}).get("mode") == "synthetic"
            )
            if synthetic_policy:
                if not exp.publication_authorized_at:
                    raise HTTPException(409, "需重新确认发布授权后再审核。")
                conflict = any(claim.get("verification", {}).get("verdict") in {"conflict", "contradicted"}
                               for claim in decision_report.get("claims", []))
                if body.unresolved_conflict:
                    raise HTTPException(422, "实质冲突须先解决，再发布合成试点经验。")
                resolution = body.conflict_resolution.strip()
                if (conflict or resolution) and not has_role(user, "admin"):
                    raise HTTPException(403, "同范围证据冲突须经管理员复核并记录解决依据。")
                if (conflict and not resolution) or _privacy_warnings(resolution):
                    raise HTTPException(422, "请填写冲突解决依据，避免填写私人联系方式。")
            if (body.unresolved_conflict or body.major_course_change) and not reason:
                raise HTTPException(status_code=422, detail="带审核标记发布时，请填写标记依据和通过理由")
        next_status = {
            "approve": "published", "return": "returned", "reject": "rejected",
            "unpublish": "withdrawn", "request_evidence": "needs_more_evidence",
            "reopen_revision": "draft", "reopen_rejected": "draft",
        }[body.action]
        # Claim the status transition before writing its source or audit entries.
        changed = db.execute(update(Experience).where(Experience.id == exp.id, Experience.status == expected)
                             .values(status=next_status).execution_options(synchronize_session=False))
        if changed.rowcount != 1:
            raise HTTPException(status_code=409, detail="记录状态已变化，请刷新后重试")
        details = {"reason": reason, "claim_group": body.claim_group}
        if governed_restore:
            details["governance_restoration"] = True
        if body.action == "approve" and synthetic_policy and body.conflict_resolution.strip():
            details["conflict_resolution"] = body.conflict_resolution.strip()
        if body.action in {"approve", "unpublish"}:
            close_publication(db, exp.id)
        if body.action == "approve":
            privacy = _privacy_warnings(exp.raw_text + " " + " ".join([exp.difficulty or "", exp.assignments or "", exp.assessment or "", exp.advice or ""]))
            if privacy:
                raise HTTPException(status_code=422, detail="发布前检测到可能的个人信息（" + "、".join(privacy) + "）。请退回或让贡献者修订文本并再次审核。")
            group = body.claim_group.strip()
            if len(group) < 2 or comparison_text(group) in UNSPECIFIED | {"general_course_experience"}:
                raise HTTPException(status_code=422, detail="通过发布前，审核员需填写该资料所支持的具体主张/主题组，避免把不同主张混算为独立证据")
            if not known_term(exp.term) and not (body.claim_review and body.claim_review.scope == "general_advice"):
                raise HTTPException(422, "适用学期不明确，请核实学期或明确审核为一般建议。")
            exp.status = "published"
            exp.review_reason = reason
            details.update(claim_group=group, unresolved_conflict=body.unresolved_conflict,
                           major_course_change=body.major_course_change)
            if exp.experience_date is not None or (exp.source and source_occurrence_date(exp.source) is not None):
                details["experience_date"] = _iso(exp.experience_date)
            source = make_internal_source(db, exp, user.id, group, body.unresolved_conflict, body.major_course_change)
            if body.public_attachment_ids and (source.permission != "full_text_allowed" or source.status != "active"):
                raise HTTPException(409, "经验来源未获全文许可，不能公开附件文字。")
            if attachment_publication.approve_publications(db, exp, body.public_attachment_ids, user.id, body.public_original_attachment_ids):
                source.updated_at = utcnow()
                details["public_attachment_ids"] = body.public_attachment_ids
                details["public_original_attachment_ids"] = body.public_original_attachment_ids
            previous_claim_review = source.claim_review
            source.claim_review = claim_review_record(db, source, group, body.claim_review, user) if body.claim_review else None
            if previous_claim_review or source.claim_review:
                details.update(previous_claim_review=previous_claim_review, claim_review=source.claim_review)
            previous_quality_review = source.quality_review
            source.quality_review = (
                quality_review_record(source, body.quality_review, user) if body.quality_review is not None else None
            )
            if previous_quality_review is not None or source.quality_review is not None:
                details.update(previous_quality_review=previous_quality_review, quality_review=source.quality_review)
            exp.published_metadata = _experience_metadata(exp)
        elif body.action == "return":
            exp.status = "returned"; exp.review_reason = reason
            if exp.source:
                exp.source.status = "withdrawn"; exp.source.withdrawal_reason = "退回修改"
        elif body.action == "reject":
            exp.status = "rejected"; exp.review_reason = reason
            if exp.source:
                exp.source.status = "withdrawn"; exp.source.withdrawal_reason = reason
        elif body.action == "unpublish":
            exp.status = "withdrawn"; exp.review_reason = reason
            if exp.source:
                exp.source.status = "withdrawn"; exp.source.withdrawal_reason = reason
        elif reopening:
            if body.action == "reopen_rejected":
                details["rejection_reason"] = exp.review_reason
            else:
                details["withdrawal_reason"] = exp.review_reason or exp.source.withdrawal_reason
            exp.status = next_status
            exp.confirmed = False
            exp.submitted_at = None
        elif body.action == "request_evidence":
            exp.status = next_status
            exp.review_reason = reason
        exp.updated_at = utcnow()
        db.add(ReviewLog(reviewer_id=user.id, experience_id=exp.id, action=body.action, reason=reason))
        operation = _record_operation(db, user.id, f"experience.{body.action}", "experience", exp.id)
        record_domain_details(db, operation, details)
        if body.action in {'approve', 'unpublish', 'return', 'reject'}:
            suspend_invalid_publications(db)
        db.commit(); db.refresh(exp)
        return {"experience": _experience_dict(exp), "message": "审核操作已记录；检索仅读取当前有效发布状态。"}

    @app.get("/api/review/queue")
    def review_queue(
        queue_status: Literal["pending_review", "published", "withdrawn", "rejected"] = "pending_review",
        course_id: int | None = Query(default=None, ge=1, le=2**63 - 1),
        term: str | None = Query(default=None, max_length=80),
        experience_id: int | None = Query(default=None, ge=1, le=2**63 - 1),
        page: int = Query(default=1, ge=1),
        limit: int = Query(default=30, ge=1, le=100),
        db: Session = Depends(get_db), user: User = Depends(require_roles("reviewer", "admin")),
    ):
        reconcile_publications(SessionLocal)
        if queue_status == "rejected" and not has_role(user, "admin"):
            raise HTTPException(status_code=403, detail="仅管理员可查看已拒绝管理队列")
        eligible = (pending_experience_filters() if queue_status == "pending_review"
                    else (Experience.status == queue_status,))
        order = (func.coalesce(Experience.submitted_at, Experience.updated_at).asc()
                 if queue_status == "pending_review" else Experience.updated_at.desc())

        filters = []
        if course_id is not None:
            filters.append(Experience.course_id == course_id)
        if term and term.strip():
            filters.append(Experience.term == term.strip())
        if experience_id is not None:
            filters.append(Experience.id == experience_id)

        count_statement = select(func.count(Experience.id)).where(*eligible)
        total = db.scalar(count_statement.where(*filters))
        queue_total = db.scalar(count_statement) if filters else total
        total_pages = (total + limit - 1) // limit
        current_page = min(page, max(1, total_pages))
        rows = db.scalars(
            select(Experience).options(joinedload(Experience.course), joinedload(Experience.submitter),
                                       joinedload(Experience.source))
            .where(*eligible, *filters).order_by(order, Experience.id)
            .offset((current_page - 1) * limit).limit(limit)
        ).all()
        courses = db.scalars(
            select(Course).where(or_(Course.active.is_(True), Course.experiences.any(and_(*eligible))))
            .order_by(Course.name, Course.school, Course.id)
        ).all()
        ids = [row.id for row in rows]
        evidence = _experience_evidence_history(db, ids)
        revisions = _experience_revision_history(db, ids)
        return {
            "results": [dict(_experience_dict(row), original_raw_text=row.original_raw_text or row.raw_text,
                             metadata_comparison=_experience_metadata_comparison(row) or (
                                 _experience_metadata_comparison(row, original=True)
                                 if queue_status != "pending_review" else None
                             ),
                             evidence_requests=evidence.get(row.id, []),
                             reopen_block_reason=_reopen_revision_block(row, user.id)
                             if queue_status in {"withdrawn", "rejected"} else None,
                             **revisions.get(row.id, {"withdrawal_history": [], "rejection_history": []}))
                        for row in rows],
            "count": len(rows), "total": total, "queue_total": queue_total,
            "page": current_page, "page_size": limit, "total_pages": total_pages,
            "courses": [{"id": course.id, "name": course.name, "school": course.school,
                         "code": course.code, "active": course.active} for course in courses],
        }

    @app.post("/api/sources")
    def register_source(
        body: SourceCreate, request_id: UUID | None = Header(None, alias="Idempotency-Key"),
        db: Session = Depends(get_db), user: User = Depends(require_roles("admin")),
    ):
        lock_catalog(db)
        request_key = request_id.hex if request_id else None
        request_digest = sha256(body.model_dump_json().encode("utf-8")).hexdigest() if request_key else None
        message = "来源已登记。仅允许范围内的内容可进入AI上下文；仅链接条目不参与评分。"
        if request_key:
            existing = db.scalar(select(SourceRecord).where(
                SourceRecord.created_by == user.id, SourceRecord.registration_request_id == request_key,
            ))
            if existing:
                if existing.registration_request_digest != request_digest:
                    raise HTTPException(409, "此登记请求已用于其他内容，请刷新后重新提交。")
                result = source_for_registry(db, existing, include_permission=True)
                db.rollback()
                return {"source": result, "message": message}
        _validate_source_url(body.url)
        course = db.get(Course, body.course_id) if body.course_id is not None else None
        if body.course_id is not None and (not course or not course.active):
            raise HTTPException(status_code=404, detail="课程不存在或未启用")
        school = course.school if course else body.school
        course_name = course.name if course else body.course_name
        if course and ((body.school and body.school != school)
                       or (body.course_name and body.course_name != course_name)):
            raise HTTPException(status_code=422, detail="填写的适用学校或课程名称与所选课程不一致")

        duplicate_id = body.duplicate_of_id
        visited: set[int] = set()
        while duplicate_id is not None:
            if duplicate_id in visited:
                raise HTTPException(status_code=422, detail="转载链存在循环，无法归并")
            visited.add(duplicate_id)
            parent = db.get(SourceRecord, duplicate_id)
            if not parent:
                raise HTTPException(
                    status_code=404, detail="重复来源指向的原始来源不存在",
                    headers={"X-Validation-Field": "duplicate_of_id"},
                )
            if (parent.school, parent.course_id, parent.course_name, parent.term, parent.claim_group) != (
                school, body.course_id, course_name, body.term, body.claim_group
            ):
                raise HTTPException(status_code=422, detail="转载与原始来源的学校、课程、学期及主张范围必须一致")
            if parent.duplicate_of_id is None:
                break
            duplicate_id = parent.duplicate_of_id

        if body.permission in ALLOWED_RAG_PERMISSIONS:
            if not body.confirm_reviewed:
                raise HTTPException(status_code=400, detail="请确认已核查出处、作者、适用范围及内容使用许可")
            if not body.content_excerpt:
                raise HTTPException(status_code=422, detail="允许摘要或全文时，请登记获准内容")
            if _privacy_warnings(body.content_excerpt):
                raise HTTPException(status_code=422, detail="登记正文或摘要可能包含邮箱或手机号，请先脱敏")
            validate_permission_basis(body)
        elif body.has_permission_evidence():
            raise HTTPException(status_code=422, detail="仅在授予摘要或全文许可时登记许可依据。")
        occurrence = _parse_date(body.experience_date)
        if occurrence is not None and occurrence.date() > utcnow().date():
            raise HTTPException(status_code=422, detail="经历日期不能晚于今天（UTC）")
        source_code = f"SRC-{uuid4().hex.upper()}"
        status_value = "active" if body.permission in {"link_only", "abstract_allowed", "full_text_allowed"} else ("withdrawn" if body.permission == "prohibited" else "pending")
        source = SourceRecord(
            source_code=source_code, title=body.title.strip(), author=body.author.strip(), organization=body.organization.strip(),
            url=body.url, link_status="unchecked", source_type=body.source_type, school=school,
            course_id=body.course_id, course_name=course_name, term=body.term,
            claim_group=body.claim_group, content_excerpt=body.content_excerpt if body.permission in ALLOWED_RAG_PERMISSIONS else "",
            permission=body.permission, status=status_value, duplicate_of_id=duplicate_id, author_verified=body.author_verified,
            official=body.official, current_official_fact=body.current_official_fact, major_course_change=body.major_course_change, unresolved_conflict=body.unresolved_conflict,
            has_concrete_scenario=body.has_concrete_scenario, has_actionable_detail=body.has_actionable_detail,
            experience_date=occurrence, published_at=_parse_date(body.published_at), obtained_at=_parse_date(body.obtained_at) or utcnow(),
            created_by=user.id, demo_data=False, registration_request_id=request_key,
            registration_request_digest=request_digest)
        db.add(source)
        db.flush()
        proof = None
        if body.permission in ALLOWED_RAG_PERMISSIONS:
            proof = record_permission_basis(db, source, body, user, body.permission)
        if body.claim_review:
            source.claim_review = claim_review_record(db, source, body.claim_group, body.claim_review, user)
            if (reason := score_eligibility_reason(source)) is not None:
                raise HTTPException(422, reason)
        details = {
            "permission": source.permission, "status": source.status, "duplicate_of_id": source.duplicate_of_id,
            "permission_record": permission_audit_ref(source, proof),
        }
        if source.claim_review:
            details["claim_review"] = source.claim_review
        if body.quality_review is not None:
            source.quality_review = quality_review_record(source, body.quality_review, user)
            details["quality_review"] = source.quality_review
        _record_operation(db, user.id, "source.register", "source", source.id, details=details)
        db.commit()
        return {"source": source_for_registry(db, source, include_permission=True), "message": message}

    @app.get("/api/sources")
    def list_sources(response: Response, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
        response.headers["Cache-Control"] = "private, no-store"
        stmt = select(SourceRecord).options(joinedload(SourceRecord.experience), joinedload(SourceRecord.duplicate_of))
        privileged = has_role(user, "admin", "reviewer")
        if privileged:
            stmt = stmt.options(joinedload(SourceRecord.permission_verifier))
        else:
            stmt = stmt.where(*public_source_filters())
        sources = db.scalars(stmt.order_by(SourceRecord.created_at.desc())).all()
        if privileged:
            admin = has_role(user, "admin")
            return {"results": [
                source_for_registry(db, item, include_permission=admin, summary=True)
                | {"can_review_claim": may_review_source_claim(user, item)} for item in sources
            ]}
        if not sources:
            return {"results": []}
        weights, version = get_score_config(db)
        score_run = ScoreRun(weights, version, utcnow())
        return {"results": [source_dict(db, item, score_run=score_run) for item in sources]}

    def may_review_source_claim(user: User, source: SourceRecord) -> bool:
        if source.experience_id is None:
            return has_role(user, "admin")
        return bool(source.experience and source.experience.submitter_id != user.id)

    @app.post("/api/sources/claim-matches")
    def suggest_claim_matches(
        body: ClaimMatches, db: Session = Depends(get_db), user: User = Depends(require_roles("reviewer", "admin")),
    ):
        if body.experience_id and body.source_id:
            raise HTTPException(422, "请选择一条待审经验或已登记来源")
        experience = db.get(Experience, body.experience_id) if body.experience_id else None
        source = db.get(SourceRecord, body.source_id) if body.source_id else None
        if (body.experience_id and not experience) or (body.source_id and not source):
            raise HTTPException(404, "记录不存在")
        if experience:
            if experience.submitter_id == user.id:
                raise HTTPException(403, "审核员不得审核自己提交的内容")
            if experience.status != "pending_review" or not experience.confirmed:
                raise HTTPException(409, "经验已离开待审核队列，请刷新")
            course = experience.course
        elif source:
            if not may_review_source_claim(user, source):
                raise HTTPException(403, "此来源的主张核查需要相应权限")
            course = source.course
        else:
            if not has_role(user, "admin"):
                raise HTTPException(403, "只有管理员可核查独立的外部来源")
            course = db.get(Course, body.course_id) if body.course_id else None
        if not course or not course.active:
            raise HTTPException(422, "请先选择已启用的目录课程")
        return {"results": review_suggestions(db, course, body, experience, source)}

    @app.put("/api/sources/{source_id}/claim-review")
    def update_claim_review(
        source_id: SourceID, body: SourceReviewUpdate, db: Session = Depends(get_db),
        user: User = Depends(require_roles("reviewer", "admin")),
    ):
        lock_catalog(db)
        source = db.get(SourceRecord, source_id)
        if not source:
            raise HTTPException(404, "来源不存在")
        if not may_review_source_claim(user, source):
            raise HTTPException(403, "此来源的主张核查需要相应权限")
        if body.expected_updated_at != _iso(source.updated_at):
            raise HTTPException(409, "来源已变更，请刷新目录后重新核查")
        previous = {"claim_group": source.claim_group, "claim_review": source.claim_review,
                    "unresolved_conflict": source.unresolved_conflict}
        recorded = claim_review_record(db, source, body.claim_group, body, user)
        source.claim_review = recorded
        source.claim_group = body.claim_group
        if body.unresolved_conflict is not None and body.unresolved_conflict != source.unresolved_conflict:
            if len(body.basis) < 2:
                raise HTTPException(422, "请填写标记或解除实质性冲突的依据")
            source.unresolved_conflict = body.unresolved_conflict
        if (reason := score_eligibility_reason(source)) is not None:
            raise HTTPException(422, reason)
        details = {
            "previous": previous, "claim_group": source.claim_group, "claim_review": recorded,
            "unresolved_conflict": source.unresolved_conflict,
        }
        if body.quality_review is not None:
            details["previous_quality_review"] = source.quality_review
            source.quality_review = quality_review_record(source, body.quality_review, user)
            details["quality_review"] = source.quality_review
        elif source.quality_review is not None and (
            previous["claim_group"] != source.claim_group
            or (previous["claim_review"] or {}).get("scope", "term_specific") != recorded["scope"]
        ):
            details["previous_quality_review"] = source.quality_review
            source.quality_review = source.quality_review | {"scenario_basis": None, "actionable_basis": None}
            details["quality_review"] = source.quality_review
        _record_operation(db, user.id, "source.claim_review", "source", source.id, details=details)
        db.commit()
        return {"source": source_for_registry(
            db, source, include_permission=has_role(user, "admin"), include_review=True,
        ), "message": "主张与来源核查已记录，当前评分已更新。"}

    @app.get("/api/sources/{source_id}/registry")
    def registry_source_detail(
        source_id: SourceID, response: Response, db: Session = Depends(get_db),
        user: User = Depends(require_roles("reviewer", "admin")),
    ):
        source = db.get(SourceRecord, source_id)
        if not source:
            raise HTTPException(404, "来源不存在")
        response.headers["Cache-Control"] = "private, no-store"
        return source_for_registry(
            db, source, include_permission=has_role(user, "admin"), include_review=may_review_source_claim(user, source),
        )

    @app.get("/api/sources/{source_id}/permission-evidence/{evidence_id}")
    def read_source_permission_evidence(
        source_id: SourceID, evidence_id: SourceID, response: Response, db: Session = Depends(get_db),
        _: User = Depends(require_roles("admin")),
    ):
        proof = db.scalar(select(SourcePermissionEvidence).join(
            SourceRecord, SourceRecord.source_code == SourcePermissionEvidence.source_code,
        ).where(SourcePermissionEvidence.id == evidence_id, SourceRecord.id == source_id))
        if not proof:
            raise HTTPException(404, "许可凭证不存在")
        response.headers["Cache-Control"] = "private, no-store"
        return {"id": proof.id, "grantor": proof.grantor, "usage": proof.usage, "reference": proof.reference,
                "locator": proof.locator, "permission": proof.permission, "verified_by": proof.verified_by,
                "verified_at": _iso(proof.verified_at), "basis": proof.basis, "url": proof.basis_url,
                "legacy": proof.legacy}

    @app.get("/api/sources/{source_id}")
    def get_source_detail(source_id: SourceID, response: Response, db: Session = Depends(get_db),
                          user: User | None = Depends(get_optional_user)):
        source = db.scalar(
            select(SourceRecord).options(joinedload(SourceRecord.experience), joinedload(SourceRecord.duplicate_of))
            .where(SourceRecord.id == source_id, *public_source_filters())
        )
        if not source:
            raise HTTPException(status_code=404, detail="来源不存在或当前不可公开访问")
        result = source_dict(db, source)
        response.headers["Cache-Control"] = "no-store"
        result["published_attachments"] = [
            {key: document[key] for key in ("attachment_id", "filename", "text", "original") if key in document}
            for document in attachment_publication.published_documents(db, [source.id]).get(source.id, [])
        ]
        if (user and has_role(user, "reviewer", "admin") and source.experience
                and source.experience.submitter_id != user.id and result["score"] is not None
                and ai_credibility.settings.ai_public_credibility and ai_credibility.enabled(source.experience)
                and source.demo_data):
            result["credibility_activation_available"] = True
            response.headers["Cache-Control"] = "private, no-store"
        return result

    @app.get("/api/sources/{source_id}/attachments/{attachment_id}/original")
    def get_public_attachment_original(source_id: SourceID, attachment_id: int, preview: bool = False,
                                       db: Session = Depends(get_db)):
        # Never authorize from client-provided metadata or a bare attachment ID.
        # Both document and binary consents, reviewer approvals and parent source
        # visibility are checked anew for every download and image preview.
        documents = attachment_publication.published_documents(db, [source_id]).get(source_id, [])
        document = next((d for d in documents if d["attachment_id"] == attachment_id and d.get("original")), None)
        unavailable = HTTPException(404, "原文件不存在或当前未获公开许可。", headers={"Cache-Control": "no-store"})
        if document is None:
            raise unavailable
        file = db.get(ExperienceAttachment, attachment_id)
        if file is None or (preview and not document["original"]["previewable"]):
            raise unavailable
        data = file.content
        if len(data) != file.byte_size or sha256(data).hexdigest() != file.sha256:
            raise unavailable
        extension = file.filename.rsplit(".", 1)[-1].lower()
        if extension not in {"txt", "docx", "pdf", "png", "jpg", "jpeg", "webp"}:
            raise unavailable
        disposition = "inline" if preview else "attachment"
        return Response(content=data, media_type=file.media_type if preview else "application/octet-stream", headers={
            "Content-Disposition": f"{disposition}; filename=\"attachment.{extension}\"; filename*=UTF-8''{quote(file.filename, safe='')}",
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'; img-src 'self'",
            "X-Robots-Tag": "noindex, noarchive",
        })

    @app.put("/api/sources/{source_id}/permission")
    def update_source_permission(source_id: SourceID, body: PermissionUpdate, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
        lock_catalog(db)
        source = db.get(SourceRecord, source_id)
        if not source:
            raise HTTPException(status_code=404, detail="来源不存在")
        _check_source_revision(source, body.expected_updated_at)
        old_permission = source.permission
        old_status = source.status
        old_excerpt = source.content_excerpt
        proof = current_permission_evidence(db, source)
        previous_record = permission_audit_ref(source, proof)
        if _privacy_warnings(body.reason):
            raise HTTPException(422, "请先移除变更理由中的私人联系方式。")

        new_excerpt = ""
        if body.permission in ALLOWED_RAG_PERMISSIONS:
            if not body.confirm_reviewed:
                raise HTTPException(400, "请确认已重新核查出处、作者、适用范围与使用许可")
            new_excerpt = body.content_excerpt
            if new_excerpt is None and old_permission == body.permission:
                new_excerpt = old_excerpt
            if not new_excerpt or _privacy_warnings(new_excerpt):
                raise HTTPException(422, "请填写获准使用且不含私人联系方式的正文或摘要。")
        elif body.has_permission_evidence():
            raise HTTPException(422, "仅在授予摘要或全文许可时登记许可依据。")

        restoring = body.permission in VISIBLE_PERMISSIONS and (
            old_status != "active" or old_permission not in VISIBLE_PERMISSIONS
        )
        if restoring and source.experience and source.experience.submitter_id == user.id:
            raise HTTPException(403, "不能恢复本人提交经验的来源。")
        if body.permission in VISIBLE_PERMISSIONS and (restoring or old_permission != body.permission
                or new_excerpt != old_excerpt or body.has_permission_evidence()):
            _check_source_reactivation(source, body.permission, new_excerpt)
        new_grant = body.permission in ALLOWED_RAG_PERMISSIONS and (
            restoring or old_permission != body.permission or new_excerpt != old_excerpt
        )
        if body.permission in ALLOWED_RAG_PERMISSIONS and source.experience_id is None:
            if new_grant or body.has_permission_evidence():
                validate_permission_basis(body)
        elif body.has_permission_evidence():
            raise HTTPException(422, "站内经验的来源许可随经验审核记录维护。")
        if restoring:
            _check_source_revision(source, body.expected_updated_at, required=True)

        replacing_evidence = body.permission in ALLOWED_RAG_PERMISSIONS and source.experience_id is None and (
            new_grant or body.has_permission_evidence()
        )
        if proof is None and (replacing_evidence or body.permission not in ALLOWED_RAG_PERMISSIONS):
            previous_record = permission_audit_ref(source, archive_legacy_permission(db, source))
        source.content_excerpt = new_excerpt
        source.permission = body.permission
        if replacing_evidence:
            proof = record_permission_basis(db, source, body, user, body.permission)
        elif body.permission not in ALLOWED_RAG_PERMISSIONS:
            clear_permission_basis(source)
            proof = None

        if body.permission in {"pending", "prohibited"}:
            source.status = "withdrawn" if body.permission == "prohibited" else "pending"
            source.withdrawal_reason = body.reason
        else:
            source.status = "active"
            if source.link_status != "invalid":
                source.withdrawal_reason = ""
        source.updated_at = utcnow()
        content_changed = old_excerpt != source.content_excerpt
        details = {
            "old_permission": old_permission, "new_permission": body.permission, "reason": body.reason,
            "old_source_status": old_status, "new_source_status": source.status,
            "content_changed": content_changed,
            "previous_permission_record": previous_record, "permission_record": permission_audit_ref(source, proof),
        }
        if content_changed and source.claim_review:
            details["invalidated_claim_review"] = source.claim_review
            source.claim_review = None
        if content_changed and source.quality_review is not None:
            details["previous_quality_review"] = source.quality_review
            source.quality_review = source.quality_review | {"scenario_basis": None, "actionable_basis": None}
            details["quality_review"] = source.quality_review
        db.flush()
        details["source_version"] = citation_snapshot(source, "")["source_version"]
        _record_operation(db, user.id, "source.permission.update", "source", source.id, details=details)
        suspend_invalid_publications(db)
        db.commit()
        db.refresh(source)
        return {"source": source_for_registry(db, source, include_permission=True),
                "message": "权限状态已更新；后续检索会即时应用当前权限和状态过滤。"}

    @app.put("/api/sources/{source_id}/link-status")
    def update_source_link_status(source_id: SourceID, body: LinkStatusUpdate, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
        lock_catalog(db)
        source = db.get(SourceRecord, source_id)
        if not source:
            raise HTTPException(status_code=404, detail="来源不存在")
        if not source.url.strip():
            raise HTTPException(status_code=409, detail="该记录使用平台内部稳定ID，无外部链接需要核验")
        _check_source_revision(source, body.expected_updated_at)
        if _privacy_warnings(body.reason):
            raise HTTPException(422, "请先移除核验理由中的私人联系方式。")
        old_status = source.link_status
        if (old_status == "invalid" and body.link_status != "invalid"
                and source.experience and source.experience.submitter_id == user.id):
            raise HTTPException(403, "不能恢复本人提交经验的来源。")
        details = {"old_status": old_status, "new_status": body.link_status, "reason": body.reason}
        if old_status == "invalid" and body.link_status != "invalid":
            if body.link_status != "verified" or body.restoration is None:
                raise HTTPException(409, "失效链接须完成恢复核查，才能重新公开。")
            details["restoration"] = _review_link_restoration(db, source, body.restoration, user)
            source.withdrawal_reason = ""
        elif body.restoration is not None:
            raise HTTPException(409, "当前链接状态已变更，请刷新目录。")
        source.link_status = body.link_status
        source.link_checked_at = utcnow()
        if body.link_status == "invalid":
            source.withdrawal_reason = body.reason.strip()
        db.flush()
        details["source_version"] = citation_snapshot(source, "")["source_version"]
        _record_operation(db, user.id, "source.link_status.update", "source", source.id,
                          details=details)
        suspend_invalid_publications(db)
        db.commit(); db.refresh(source)
        messages = {
            "invalid": "链接已标记失效，已从公开搜索和 AI 问答中排除。",
            "unchecked": "链接已设为待核验。AI 问答引用外部链接前须核验。",
            "verified": "链接已核验。AI 问答将按使用许可和适用范围筛选证据。",
        }
        return {"source": source_for_registry(db, source, include_permission=True), "message": messages[body.link_status]}

    @app.get("/api/credibility")
    def credibility(course_id: int | None = None, db: Session = Depends(get_db)):
        course_school = None
        if course_id:
            course = db.get(Course, course_id)
            course_school = course.school if course else None
        stmt = select(SourceRecord).options(joinedload(SourceRecord.duplicate_of), joinedload(SourceRecord.experience)).where(
            *public_source_filters(include_reposts=True))
        if course_id:
            stmt = stmt.where(SourceRecord.course_id == course_id)
        rows = db.scalars(stmt).all()
        # 跨校资料不能作为本校课程事实证据：来源学校必须与所选课程学校一致。
        if course_id and course_school:
            rows = [item for item in rows if bool(item.school) and item.school == course_school]
        weights, version = get_score_config(db)
        scored = score_sources(rows, weights, version, db=db)
        return {"results": scored, "weights": weights, "rule_version": version, "formula": score_formula(weights),
                "note": "分数用于提示证据质量，不是事实为真的概率。转载不计为独立来源；‘最可信参考’是当前候选内的相对排序。"}

    def current_qa_source_ids(db: Session, ids: list[int], started_at: datetime) -> set[int]:
        if not ids:
            return set()
        return set(db.scalars(select(SourceRecord.id).where(
            SourceRecord.id.in_(ids), SourceRecord.updated_at <= started_at, *ai_evidence_filters(),
        )))

    @app.post("/api/qa")
    async def ask_question(
        body: QuestionRequest, db: Session = Depends(get_db), user: User | None = Depends(get_optional_user),
    ):
        user_id = user.id if user else None
        question = body.question.strip()
        if sum(ch.isalnum() for ch in question) < 2:
            raise HTTPException(status_code=422, detail="请输入至少2个字符的关键词或问题")
        private = bool(PRIVATE_REQUEST.search(question) or _privacy_warnings(question))
        course_id, term = (None, None) if private else resolve_scope(db, question, body.course_id, body.term)
        started_at = utcnow()

        def fresh_qa_source_ids(ids: list[int]) -> set[int]:
            with SessionLocal() as check_db:
                return current_qa_source_ids(check_db, ids, started_at)

        official_only = bool(OFFICIAL_QUESTION.search(question))
        historical = bool(HISTORICAL_APPLICABILITY.search(question))
        information = interface_information(question) if not private else None
        next_view = None
        clarification = None
        retrieval_attempted = False
        score_run = None
        evidence, used_ids = [], []
        model_mode = "insufficient"
        if private:
            answer_text = "本平台仅使用获准公开的课程资料。请移除联系方式及私人内容后再提问。"
        elif information:
            answer_text, next_view = information
            model_mode = "rule-information" if next_view == "scoring" else "app-information"
        elif course_id is None and (official_only or historical or UNSPECIFIED_COURSE.search(question)):
            clarification = "course"
            answer_text = "请先选择已收录的学校及课程，以便核对适用范围。"
        elif term is None and (official_only or historical):
            clarification = "term"
            answer_text = "请先选择要核对的学期，便于区分不同学期的课程安排和经验。"
        else:
            retrieval_attempted = True
            weights, version = get_score_config(db)
            score_run = ScoreRun(weights, version, started_at)
            evidence = await retrieve_evidence(
                db, question, course_id=course_id, term=term, official_only=official_only and not historical,
                historical=historical, score_run=score_run, validate_candidates=fresh_qa_source_ids,
            )
            with SessionLocal() as check_db:
                current_ids = current_qa_source_ids(check_db, [item["id"] for item in evidence], started_at)
                evidence = [item for item in evidence if item["id"] in current_ids]
                if any(not qa_claim_evidence.still_current(check_db, item, score_run.version) for item in evidence):
                    evidence = []
            answer_text, model_mode, used_ids = await answer_from_evidence(question, evidence)
            if official_only and not used_ids:
                answer_text = "暂未找到能回答此问题的已审核官方资料。请向任课教师核查，或查看适用学期的官方课程公告。"
        if clarification:
            return {"answer_id": None, "can_vote": False, "question": body.question, "answer": answer_text,
                    "sufficiency": "insufficient", "model_mode": model_mode, "citations": [],
                    "clarification": clarification, "course_id": course_id, "notice": "", "demo_warning": ""}
        if used_ids:
            # Start a fresh, short write transaction shared with source and catalog changes.
            db.rollback()
            try:
                lock_catalog(db)
                current_ids = current_qa_source_ids(db, [item["id"] for item in evidence], started_at)
            except SQLAlchemyError as error:
                db.rollback()
                raise HTTPException(503, "回答和引用未保存，请稍后重试。") from error
            if (len(current_ids) != len(evidence)
                    or not ai_credibility.qa_scores_current(db, score_run, evidence)
                    or any(not qa_claim_evidence.still_current(db, item, score_run.version) for item in evidence)):
                answer_text = "原资料的引用资格已变更，请重新提问。"
                model_mode, used_ids, evidence = "insufficient", [], []
        evidence_by_id = {item["id"]: item for item in evidence}
        if any(source_id not in evidence_by_id for source_id in used_ids) or len(set(used_ids)) > 6:
            answer_text = "暂未找到足够资料支持结论，请重新提问。"
            used_ids, model_mode = [], "insufficient"
        used = [evidence_by_id[source_id] for source_id in dict.fromkeys(used_ids)]
        related_materials = []
        if retrieval_attempted and not used and course_id and not (official_only or historical):
            # Separate navigation from evidence. This can help the user find a
            # file despite an unanswered specific question; it never reaches AI
            # providers, creates a citation, or counts toward credibility.
            selected = db.get(Course, course_id)
            result = search_sources(db, course_id=course_id, term=term, limit=5)
            related_materials = [
                {key: row.get(key) for key in ("id", "source_code", "title", "course_name", "term",
                                              "navigation_only", "public_attachment_count")}
                for row in result["results"]
            ]
            if selected and course_overview(question, [selected.name, selected.code, selected.school, term]):
                answer_text = (f"「{selected.name}」有已发布的浏览资料，但目前没有符合 AI 引用条件的正文。"
                               "可查看下方来源，核查许可状态及外部链接。" if related_materials else
                               f"「{selected.name}」" + (f"在 {term} " if term else "") +
                               "暂无已发布且许可有效的资料。待审核、已下架或未授权资料不会进入 AI 问答。"
                               + ("可尝试切换为不指定学期。" if term else "请先提交课程资料并完成审核。"))
            elif related_materials:
                answer_text += "\n\n没有找到直接回答该问题的摘录；下方列出同一课程的其他已发布资料，仅供查阅，不作为本题证据。"
        primary = [item for item in used if item.get("citation_use") != "supplement"]
        has_conflict = any(item.get("unresolved_conflict") for item in evidence)
        conflicts = bool(primary and has_conflict)
        for item in used:
            item["stance"] = ("conflicts" if item.get("unresolved_conflict") else
                              "context" if item["citation_use"] == "supplement" else "supports")
        origins = {item["independent_origin"] for item in primary if item.get("independent_origin") is not None}
        if information or (model_mode == "course-overview" and used):
            sufficiency = "informational"
        elif not primary:
            sufficiency = "insufficient"
        elif conflicts:
            sufficiency = "conflict"
        elif len(origins) < 2:
            sufficiency = "limited"
            if len(primary) > 1:
                answer_text += "\n\n样本有限：尚未核实两条可独立佐证的主要资料。"
        else:
            sufficiency = "supported"
        stats_term = term if term and re.fullmatch(r"20[0-9]{2}[春夏秋冬]", term) else None
        answer = AnswerRecord(question=question, answer_text=answer_text,
                              user_id=user_id, course_id=course_id, term=stats_term,
                              evidence_gap=retrieval_attempted and not primary and model_mode != "course-overview", sufficiency=sufficiency,
                              note="; ".join(sorted({item.get("scope_note", "") for item in evidence if item.get("scope_note")})), model_mode=model_mode)
        if user_id is not None and used and score_run is not None:
            answer.score_replay = capture_score_replay(score_run, used, conflicts)
        links = []
        try:
            db.add(answer)
            db.flush()
            sources = {source.id: source for source in db.scalars(select(SourceRecord).where(
                SourceRecord.id.in_([item["id"] for item in used])))} if used else {}
            for item in used:
                timeliness = item["timeliness"]
                score_date = datetime.fromisoformat(timeliness["reference_date"]) if timeliness else None
                quote = citation_excerpt(item)
                link = EvidenceLink(
                    answer_id=answer.id, source_id=item["id"], claim=quote,
                    citation_snapshot=citation_snapshot(sources[item["id"]], quote) | (
                        qa_claim_evidence.snapshot(item) if "_qa_span" in item else
                        {"attachment": item["_attachment_citation"], "source_excerpt_span": None}
                        if "_attachment_citation" in item else {}),
                    stance=item["stance"],
                    citation_use=item["citation_use"], scope_note=item.get("scope_note"), relevance_score=item.get("relevance", 0), score_a=item["score_a"], score_s=item["score_s"],
                    score_t=item["score_t"], score_d=item["score_d"], credibility_score=item["score"],
                    credibility_grade=item["grade"], rule_version=item["rule_version"], score_reference_date=score_date,
                    timeliness=timeliness, quality_breakdown=item.get("quality_breakdown"),
                )
                links.append(link)
                db.add(link)
            db.commit()
        except SQLAlchemyError as error:
            db.rollback()
            raise HTTPException(503, "回答和引用未保存，请稍后重试。") from error
        citations = []
        for item, link in zip(used, links, strict=True):
            citations.append({"id": item["id"], "evidence_link_id": link.id if user_id is not None else None,
                              "source_code": item["source_code"], "title": item["title"], "author": item.get("author"),
                              "source_type": item["source_type"], "url": item.get("url"), "school": item.get("school"),
                              "course_name": item.get("course_name"), "term": item.get("term"),
                              "score": item.get("score"), "grade": item.get("grade"),
                              "rule_version": item["rule_version"], "score_reference_date": item["score_reference_date"],
                              **citation_rank(item, conflicts),
                              "score_a": item.get("score_a"), "score_s": item.get("score_s"), "score_t": item.get("score_t"), "score_d": item.get("score_d"),
                              "timeliness": item["timeliness"], "agreement": item.get("agreement"),
                              **({"claim_type": item["_qa_claim"]["kind"],
                                  "claim_assessment": item["_qa_claim"]["assessment"]}
                                 if "_qa_claim" in item else {}),
                              "quality_breakdown": item.get("quality_breakdown"),
                              "limitations": item.get("limitations", []), "citation_use": item["citation_use"],
                              **({"attachment_filename": item["_attachment_citation"]["filename"]}
                                 if "_attachment_citation" in item else {}),
                              "quote": citation_excerpt(item), "stance": item["stance"], "scope_note": item.get("scope_note", ""), "demo_data": item.get("demo_data", False)})
        return {"answer_id": answer.id, "can_vote": user_id is not None, "question": body.question, "answer": answer_text, "sufficiency": answer.sufficiency,
                "model_mode": model_mode, "citations": citations, "next_view": next_view,
                "related_materials": related_materials, "course_id": course_id, "term": term,
                "evidence_has_conflict": bool(used and has_conflict),
                "scoring_rule": {"version": score_run.version, "weights": score_run.weights,
                                 "formula": score_formula(score_run.weights)} if score_run is not None else None,
                "notice": "可信度分数是证据质量提示，不是事实为真的概率。" + ("存在冲突，需并列核对来源。" if conflicts else ""),
                "demo_warning": "部分候选为合成演示数据。" if any(item.get("demo_data") for item in citations) else ""}

    @app.get("/api/answers")
    def answer_history(
        response: Response, page: int = Query(1, ge=1), limit: int = Query(10, ge=1, le=50),
        db: Session = Depends(get_db), user: User = Depends(get_current_user),
    ):
        owned = and_(AnswerRecord.user_id == user.id, AnswerRecord.deleted_at.is_(None))
        total = db.scalar(select(func.count(AnswerRecord.id)).where(owned))
        total_pages = (total + limit - 1) // limit
        current_page = min(page, max(total_pages, 1))
        rows = db.execute(
            select(AnswerRecord.id, AnswerRecord.question, AnswerRecord.term, AnswerRecord.created_at,
                   Course.name.label("course_name"))
            .outerjoin(Course, Course.id == AnswerRecord.course_id).where(owned)
            .order_by(AnswerRecord.created_at.desc(), AnswerRecord.id.desc())
            .offset((current_page - 1) * limit).limit(limit)
        ).all()
        response.headers["Cache-Control"] = "private, no-store"
        return {"results": [{"id": row.id, "question": row.question, "term": row.term,
                             "course_name": row.course_name, "created_at": _iso(row.created_at)} for row in rows],
                "count": len(rows), "total": total, "page": current_page, "page_size": limit, "total_pages": total_pages}

    @app.get("/api/answers/{answer_id}")
    def answer_detail(
        answer_id: int, response: Response, db: Session = Depends(get_db), user: User = Depends(get_current_user),
    ):
        unavailable = "回答记录不存在或不可访问"
        if not 1 <= answer_id <= 2**63 - 1:
            raise HTTPException(status_code=404, detail=unavailable)
        answer = db.scalar(select(AnswerRecord).where(AnswerRecord.id == answer_id, AnswerRecord.user_id == user.id,
                                                      AnswerRecord.deleted_at.is_(None)))
        if not answer:
            raise HTTPException(status_code=404, detail=unavailable)
        response.headers["Cache-Control"] = "private, no-store"
        course = db.get(Course, answer.course_id) if answer.course_id is not None else None
        summary = {"id": answer.id, "question": answer.question, "created_at": _iso(answer.created_at),
                   "course_id": answer.course_id, "course_name": course.name if course else None, "term": answer.term}
        replacement_id = feedback_closure.owner_replacement(db, answer)
        if replacement_id is not None:
            summary["replacement_answer_id"] = replacement_id
        links = db.scalars(select(EvidenceLink).options(joinedload(EvidenceLink.source))
                           .where(EvidenceLink.answer_id == answer_id).order_by(EvidenceLink.id)).all()
        current_source_ids = set(db.scalars(
            select(SourceRecord.id).join(EvidenceLink, EvidenceLink.source_id == SourceRecord.id)
            .where(EvidenceLink.answer_id == answer_id, SourceRecord.updated_at <= answer.created_at,
                   *ai_evidence_filters())
        ))
        if any(link.source_id not in current_source_ids or not qa_claim_evidence.historical_quote_current(db, link)
               for link in links):
            return {**summary, "answer": "原回答的资料或引用资格已变更，请重新提问。",
                    "sufficiency": "insufficient", "evidence_unavailable": True, "citations": []}
        replays = replay_citations(db, answer.score_replay, links)
        formulas = {}
        citations = []
        for link in links:
            if link.rule_version not in formulas:
                try:
                    weights, _ = get_score_config(db, link.rule_version)
                    formulas[link.rule_version] = score_formula(weights)
                except ScoreRuleError:
                    formulas[link.rule_version] = None
            fallback_status = "unscored" if link.credibility_score is None else "missing"
            citations.append({
                "source_id": link.source_id, "evidence_link_id": link.id,
                "source_code": link.source.source_code, "title": link.source.title,
                **({"attachment_filename": link.citation_snapshot["attachment"]["filename"]}
                   if (link.citation_snapshot or {}).get("attachment") else {}),
                "claim": link.claim, "stance": link.stance, "citation_use": link.citation_use,
                "scope_note": link.scope_note, "relevance_score": link.relevance_score,
                "credibility_score": link.credibility_score, "credibility_grade": link.credibility_grade,
                "rule_version": link.rule_version, "score_formula": formulas[link.rule_version],
                "score_a": link.score_a, "score_s": link.score_s, "score_t": link.score_t, "score_d": link.score_d,
                "timeliness": link.timeliness, "quality_breakdown": link.quality_breakdown,
                "score_reference_date": _iso(link.score_reference_date),
                **replays.get(link.id, {"replay_status": fallback_status}),
            })
        return {**summary, "answer": answer.answer_text, "sufficiency": answer.sufficiency,
                "evidence_unavailable": False, "citations": citations}

    @app.delete("/api/answers/{answer_id}", status_code=204, response_class=Response)
    def delete_answer(answer_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
        unavailable = "回答记录不存在或不可访问"
        if not 1 <= answer_id <= 2**63 - 1:
            raise HTTPException(status_code=404, detail=unavailable)
        now = utcnow()
        lock_catalog(db)
        # Reserve the ID so SQLite cannot reuse it for an answer referenced by earlier feedback.
        erased = db.execute(update(AnswerRecord).where(
            AnswerRecord.id == answer_id, AnswerRecord.user_id == user.id, AnswerRecord.deleted_at.is_(None),
        ).values(user_id=None, question="", answer_text="", note="", course_id=None, term=None,
                 evidence_gap=None, helpfulness=None, sufficiency="unknown", model_mode="", created_at=now,
                 score_replay=None, deleted_at=now))
        if erased.rowcount != 1:
            raise HTTPException(status_code=404, detail=unavailable)
        db.execute(update(Feedback).where(Feedback.id.in_(
            select(FeedbackCitationContext.feedback_id).where(FeedbackCitationContext.answer_id == answer_id),
        )).values(submission_digest=None))
        db.execute(update(FeedbackCitationContext).where(FeedbackCitationContext.answer_id == answer_id)
                   .values(answer_id=None, evidence_link_id=None, snapshot={}))
        db.execute(delete(EvidenceLink).where(EvidenceLink.answer_id == answer_id))
        db.commit()
        return Response(status_code=204, headers={"Cache-Control": "private, no-store"})

    @app.post("/api/feedback")
    def submit_feedback(body: FeedbackCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
        if _privacy_warnings(body.description) or LEGACY_CONTEXT_MARKER.strip() in body.description:
            raise HTTPException(422, "反馈说明请勿包含私人联系方式或旧版引用上下文。")
        if body.citation is not None and body.target_type != "source":
            raise HTTPException(422, "引用反馈必须关联来源。")
        lock_catalog(db)
        context = None
        if body.citation is not None:
            context = verified_citation(db, user.id, body.citation, body.target_id)
        else:
            target_model = {"experience": Experience, "answer": AnswerRecord, "source": SourceRecord}[body.target_type]
            target = db.get(target_model, body.target_id)
            if not target or (body.target_type == "answer" and (target.user_id != user.id or target.deleted_at)):
                raise HTTPException(404, TARGET_UNAVAILABLE)
            if body.target_type == "source" and body.category == "irrelevant_citation":
                if not db.scalar(select(SourceRecord.id).where(SourceRecord.id == target.id, *ai_evidence_filters())):
                    raise HTTPException(404, TARGET_UNAVAILABLE)
            elif not has_role(user, "reviewer", "admin"):
                filters = public_source_filters()
                if body.target_type == "source":
                    accessible = db.scalar(select(SourceRecord.id).where(SourceRecord.id == target.id, *filters))
                elif body.target_type == "experience" and target.submitter_id != user.id:
                    accessible = db.scalar(select(SourceRecord.id).where(SourceRecord.experience_id == target.id, *filters))
                else:
                    accessible = target.id
                if not accessible:
                    raise HTTPException(404, TARGET_UNAVAILABLE)
        digest = feedback_digest(body.target_type, body.target_id, body.category, body.description, body.citation,
                                 body.request_id.hex if body.request_id else None)
        item = (db.scalar(select(Feedback).where(Feedback.user_id == user.id, Feedback.submission_digest == digest))
                if digest is not None else None)
        if item is None:
            item = Feedback(feedback_code=f"FB-{uuid4().hex[:8].upper()}", user_id=user.id,
                            target_type=body.target_type, target_id=body.target_id, category=body.category,
                            description=body.description, status="pending", submission_digest=digest)
            db.add(item)
            db.flush()
            if context is not None:
                context.feedback_id = item.id
                db.add(context)
                if workflow_queue.trusted_demo_user(user):
                    source = db.get(SourceRecord, item.target_id)
                    item.demo_review = bool(source and source.demo_data)
                    db.flush()
                    workflow_queue.enqueue_feedback(db, item, user)
            db.commit()
        return {"feedback_id": item.id, "feedback_code": item.feedback_code, "status": item.status,
                "message": "反馈已记录；审核确认前不会直接改写知识库。此功能属于P1。"}

    @app.get("/api/feedback")
    def list_feedback(response: Response, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
        can_review = has_role(user, "admin", "reviewer")
        statement = (select(Feedback, FeedbackCitationContext)
                     .outerjoin(FeedbackCitationContext, FeedbackCitationContext.feedback_id == Feedback.id)
                     .order_by(Feedback.created_at.desc(), Feedback.id.desc()))
        if not can_review:
            statement = statement.where(Feedback.user_id == user.id)
        rows = db.execute(statement).all()
        source_ids = {feedback.target_id for feedback, context in rows if context and context.answer_id is not None}
        sources = {source.id: source for source in db.scalars(select(SourceRecord).where(
            SourceRecord.id.in_(source_ids), *ai_evidence_filters()))} if source_ids else {}
        response.headers["Cache-Control"] = "private, no-store"
        results = []
        for feedback, context in rows:
            description, marker, _ = feedback.description.partition(LEGACY_CONTEXT_MARKER)
            last = feedback_closure.latest_event(db, feedback, "feedback.handle", "feedback.reopen", "feedback.supplement")
            owner_replacement = (feedback.user_id == user.id
                                 and (feedback.target_type == "answer" or context and context.answer_id))
            results.append({
                "id": feedback.id, "feedback_code": feedback.feedback_code, "target_type": feedback.target_type,
                "target_id": feedback.target_id, "category": feedback.category, "description": description,
                "status": feedback.status, "handling_note": feedback.handling_note,
                "created_at": _iso(feedback.created_at), "handled_at": _iso(feedback.handled_at),
                "can_supplement": feedback.user_id == user.id and feedback.status == "needs_more_evidence",
                "can_handle": can_review and not self_review(db, feedback, user.id),
                "can_link_replacement": bool(owner_replacement),
                "event_id": last.id if last else None,
                "reopened": bool(last and last.action == "feedback.reopen"),
                **({"correction_recorded": True} if feedback.status == "updated" and feedback.resolution_log_id else {}),
                **({"workflow_progress": workflow_queue.projection(workflow_queue.latest_task(db, "feedback", feedback.id))}
                   if workflow_queue.enabled() and feedback.demo_review else {}),
                **({"resolution_log_id": feedback.resolution_log_id} if can_review else {}),
                **({"legacy_citation_context": True} if marker else {}),
                **({"verification_pilot": True} if can_review and context is not None
                   and feedback_review_enabled(feedback, user) else {}),
                **({"citation_context": citation_feedback_view(db, feedback, context, sources.get(feedback.target_id), user.id)}
                   if context is not None else {}),
            })
        return {"results": results}

    @app.get("/api/feedback/{feedback_id}/source")
    def read_feedback_source(
        feedback_id: SourceID, response: Response, db: Session = Depends(get_db),
        _: User = Depends(require_roles("reviewer", "admin")),
    ):
        source = db.scalar(select(SourceRecord).join(
            Feedback, and_(Feedback.target_type == "source", Feedback.target_id == SourceRecord.id),
        ).where(Feedback.id == feedback_id))
        if not source:
            raise HTTPException(404, "反馈的关联来源不可用。")
        context = db.get(FeedbackCitationContext, feedback_id)
        if context is not None:
            if not current_feedback_citation(db, db.get(Feedback, feedback_id), context, source):
                raise HTTPException(404, "原引用依据已变更或不可用。")
        response.headers["Cache-Control"] = "private, no-store"
        return source_dict(db, source)

    @app.get("/api/feedback/{feedback_id}/history")
    def read_feedback_history(
        feedback_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user),
    ):
        if not 1 <= feedback_id <= 2**63 - 1:
            raise HTTPException(status_code=404, detail="反馈记录不存在或不可访问")
        statement = select(Feedback).where(Feedback.id == feedback_id)
        if not has_role(user, "reviewer", "admin"):
            statement = statement.where(Feedback.user_id == user.id)
        feedback = db.scalar(statement)
        if not feedback:
            raise HTTPException(status_code=404, detail="反馈记录不存在或不可访问")
        return {"results": feedback_history(db, feedback)}

    @app.post("/api/feedback/{feedback_id}/supplements")
    def supplement_feedback(
        feedback_id: int, body: FeedbackSupplement, db: Session = Depends(get_db),
        user: User = Depends(get_current_user),
    ):
        if not 1 <= feedback_id <= 2**63 - 1:
            raise HTTPException(status_code=404, detail="反馈记录不存在或不可访问")
        lock_catalog(db)
        owner_id = user.id
        owned_case = select(Feedback).where(Feedback.id == feedback_id, Feedback.user_id == owner_id)
        if not db.scalar(owned_case):
            raise HTTPException(status_code=404, detail="反馈记录不存在或不可访问")
        if _privacy_warnings(body.description):
            raise HTTPException(status_code=422, detail="补充说明可能包含私人联系方式，请先脱敏。")
        requested_at = _parse_date(body.requested_at)
        saved = db.execute(update(Feedback).where(
            Feedback.id == feedback_id, Feedback.user_id == owner_id,
            Feedback.status == "needs_more_evidence", Feedback.handled_at == requested_at,
        ).values(status="pending", resolution_log_id=None).execution_options(synchronize_session=False))
        if saved.rowcount == 1:
            operation = _record_operation(db, owner_id, FEEDBACK_SUPPLEMENT_ACTION, "feedback", feedback_id, details={
                "status": "pending", "previous_status": "needs_more_evidence", "requested_at": _iso(requested_at),
            })
            record_private_feedback_text(db, operation, body.description)
            case = db.get(Feedback, feedback_id, populate_existing=True)
            workflow_queue.enqueue_feedback(db, case, user)
            db.commit()
            return {"id": feedback_id, "status": "pending"}

        db.rollback()
        if matching_supplement(db, feedback_id, _iso(requested_at), body.description):
            feedback = db.scalar(owned_case)
            if feedback:
                return {"id": feedback_id, "status": feedback.status}
        raise HTTPException(status_code=409, detail="补证请求已处理或发生变化，请刷新反馈列表。")

    @app.get("/api/feedback/{feedback_id}/resolutions")
    def list_feedback_resolutions(feedback_id: int, status: Literal["updated", "withdrawn"],
                                  db: Session = Depends(get_db), user: User = Depends(require_roles("reviewer", "admin"))):
        feedback = db.get(Feedback, feedback_id)
        if not feedback:
            raise HTTPException(status_code=404, detail="反馈记录不存在")
        if self_review(db, feedback, user.id):
            raise HTTPException(403, "不能处理本人提交或涉及本人经验的反馈。")
        return {"results": [
            {"id": row.id, "action": row.action, "created_at": _iso(row.created_at)}
            for row in feedback_closure.proofs(db, feedback, status)
        ]}

    @app.post("/api/feedback/{feedback_id}/replacement")
    def link_feedback_replacement(feedback_id: SourceID, body: feedback_closure.Replacement,
                                  db: Session = Depends(get_db), user: User = Depends(get_current_user)):
        lock_catalog(db)
        feedback = db.get(Feedback, feedback_id)
        if feedback is None:
            raise HTTPException(404, "反馈记录不存在或不可访问。")
        proof = feedback_closure.record_replacement(db, feedback, user, body.answer_id)
        db.commit()
        return {"id": proof.id, "status": "recorded"}

    @app.post("/api/feedback/{feedback_id}/reopen")
    def reopen_feedback(feedback_id: SourceID, body: feedback_closure.Reopening, db: Session = Depends(get_db),
                        user: User = Depends(require_roles("reviewer", "admin"))):
        lock_catalog(db)
        feedback = db.get(Feedback, feedback_id)
        if feedback is None:
            raise HTTPException(404, "反馈记录不存在或不可访问。")
        if self_review(db, feedback, user.id):
            raise HTTPException(403, "不能重新开启本人提交或涉及本人经验的反馈。")
        reopened = feedback_closure.reopen(db, feedback, user, body)
        db.commit()
        return {"id": feedback.id, "status": feedback.status, "reopened": reopened}

    @app.patch("/api/feedback/{feedback_id}")
    def handle_feedback(feedback_id: int, body: FeedbackHandle, db: Session = Depends(get_db), user: User = Depends(require_roles("reviewer", "admin"))):
        lock_catalog(db)
        feedback = db.get(Feedback, feedback_id)
        if not feedback:
            raise HTTPException(status_code=404, detail="反馈记录不存在")
        if self_review(db, feedback, user.id):
            raise HTTPException(403, "不能处理本人提交或涉及本人经验的反馈。")
        if feedback.status not in {"pending", "needs_more_evidence"}:
            raise HTTPException(status_code=409, detail="反馈已结案")
        latest = feedback_closure.latest_event(db, feedback, "feedback.handle", "feedback.reopen", "feedback.supplement")
        latest_reopen = feedback_closure.latest_event(db, feedback, "feedback.reopen")
        if ((body.expected_event_id is not None or latest_reopen is not None)
                and body.expected_event_id != (latest.id if latest else None)):
            raise HTTPException(409, "反馈状态已变更，请刷新。")
        note = body.handling_note.strip()
        if _privacy_warnings(note):
            raise HTTPException(422, "请先移除处理说明中的私人联系方式。")
        if body.status == "needs_more_evidence" and len(note) < 5:
            raise HTTPException(422, "请具体说明需要补充的资料及范围。")
        if len(note) < 2:
            raise HTTPException(status_code=422, detail="请填写处理结果或维持原样的理由")
        resolution_id = body.resolution_log_id
        if needs_resolution(feedback, body.status):
            if resolution_id is None or not feedback_closure.proofs(db, feedback, body.status, resolution_id):
                raise HTTPException(status_code=409, detail="请先完成对应更正或下架，并选择该反馈的处理记录")
        elif resolution_id is not None:
            raise HTTPException(status_code=422, detail="当前处理状态无需关联处理记录")
        details = {}
        if body.status == "disputed":
            if body.dispute is None:
                raise HTTPException(422, "请选择争议类别、依据及下一步。")
            previous = feedback_closure.latest_event(db, feedback, "feedback.handle")
            details = feedback_closure.dispute_basis(db, feedback, body.dispute, previous)
        elif body.dispute is not None:
            raise HTTPException(422, "仅争议结论需要结构化争议记录。")
        if not record_handling(db, feedback, status=body.status, note=note,
                               actor_id=user.id, resolution_id=resolution_id, details=details):
            raise HTTPException(status_code=409, detail="反馈已更新，请刷新后重试")
        if feedback.target_type == "experience":
            db.add(ReviewLog(reviewer_id=user.id, experience_id=feedback.target_id, action=f"feedback.{body.status}", reason=""))
        db.commit()
        db.refresh(feedback)
        return {"id": feedback.id, "status": feedback.status, "handling_note": feedback.handling_note,
                "handled_at": _iso(feedback.handled_at), "resolution_log_id": feedback.resolution_log_id}

    def lock_admin_account_edit(db: Session, user: User) -> None:
        session_version = user.session_version
        lock_catalog(db)
        db.refresh(user)
        if not user_can_sign_in(user) or user.session_version != session_version:
            raise HTTPException(status_code=401, detail="登录已失效，请重新登录")
        if not has_role(user, "admin"):
            raise HTTPException(status_code=403, detail="当前账号已无管理员权限")

    def account_for_admin(actor: User, item: User) -> dict:
        return serialize_user(item) | {
            "editable_roles": editable_roles_for(actor, item),
            "can_change_status": can_manage_account_status(actor, item),
            "status_version": item.session_version,
            "password_setup_pending": item.password_setup_pending,
            "can_reissue_setup": (item.active and item.password_setup_pending and can_manage_account_status(actor, item)),
            "can_reset_password": (item.active and not item.password_setup_pending and can_manage_account_status(actor, item)),
        }

    @app.get("/api/admin/users")
    def list_users(db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
        users = db.scalars(select(User).order_by(User.id)).all()
        return {"results": [account_for_admin(user, item) for item in users]}

    def password_link_response(
        actor: User, user: User, token: str, status_code: int = 200, *, reset: bool = False,
    ) -> JSONResponse:
        token_key = "reset_token" if reset else "setup_token"
        return JSONResponse(
            {
                "user": account_for_admin(actor, user), token_key: token,
                "expires_at": user.setup_expires_at.isoformat() + "Z",
            },
            status_code=status_code,
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/admin/users", status_code=201)
    def create_account(
        body: AccountCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("admin")),
    ):
        if not body.username.isprintable() or body.username.casefold() in DEMO_USERNAMES:
            raise HTTPException(status_code=422, detail="请使用可显示且非演示账号的用户名。")
        lock_admin_account_edit(db, user)
        roles = set(body.roles)
        if "super_admin" in roles:
            raise HTTPException(status_code=403, detail="超级管理员账号由部署人员创建。")
        if "admin" in roles and not has_role(user, "super_admin"):
            raise HTTPException(status_code=403, detail="只有超级管理员可开通普通管理员账号。")
        username_lookup = select(User.id).where(User.username == body.username)
        duplicate_username = "此用户名已存在。"
        if db.scalar(username_lookup):
            raise HTTPException(status_code=409, detail=duplicate_username)
        target = User(
            username=body.username, display_name=body.display_name or body.username,
            password_hash="", roles=sorted(roles), active=True, password_setup_pending=True,
        )
        setup_token = issue_setup_token(target)
        db.add(target)
        try:
            db.flush()
            _record_operation(db, user.id, "user.create", "user", target.id, details={
                "username": target.username, "roles": target.roles, "setup_expires_at": _iso(target.setup_expires_at),
            })
            db.commit()
        except IntegrityError:
            db.rollback()
            if db.scalar(username_lookup):
                raise HTTPException(status_code=409, detail=duplicate_username)
            raise
        return password_link_response(user, target, setup_token, status_code=201)

    @app.post("/api/admin/users/{target_user_id}/setup-link")
    def reissue_setup_link(
        target_user_id: int, db: Session = Depends(get_db), user: User = Depends(require_roles("admin")),
    ):
        if not 1 <= target_user_id <= 2**63 - 1:
            raise HTTPException(status_code=404, detail="用户不存在")
        lock_admin_account_edit(db, user)
        target = db.get(User, target_user_id)
        if not target:
            raise HTTPException(status_code=404, detail="用户不存在")
        if not can_manage_account_status(user, target):
            raise HTTPException(status_code=403, detail="当前账号无权为该用户生成设置链接。")
        if not target.active or not identity_allowed(target.username) or not target.password_setup_pending:
            raise HTTPException(status_code=409, detail="仅可为已启用且待设置密码的账号生成链接。")
        setup_token = issue_setup_token(target)
        _record_operation(db, user.id, "user.setup.reissue", "user", target.id,
                          details={"setup_expires_at": _iso(target.setup_expires_at)})
        db.commit()
        return password_link_response(user, target, setup_token)

    @app.post("/api/admin/users/{target_user_id}/reset-link")
    def issue_password_reset(
        target_user_id: int, db: Session = Depends(get_db), user: User = Depends(require_roles("admin")),
    ):
        if not 1 <= target_user_id <= 2**63 - 1:
            raise HTTPException(status_code=404, detail="用户不存在")
        lock_admin_account_edit(db, user)
        target = db.get(User, target_user_id)
        if not target:
            raise HTTPException(status_code=404, detail="用户不存在")
        if not can_manage_account_status(user, target):
            raise HTTPException(status_code=403, detail="当前账号无权为该用户生成密码重置链接。")
        if not target.active or not identity_allowed(target.username) or target.password_setup_pending:
            raise HTTPException(status_code=409, detail="仅可为已启用且已设置密码的账号生成重置链接。")
        reset_token = issue_setup_token(target)
        _record_operation(db, user.id, "user.password_reset.issue", "user", target.id,
                          details={"expires_at": _iso(target.setup_expires_at)})
        db.commit()
        return password_link_response(user, target, reset_token, reset=True)

    @app.patch("/api/admin/users/{target_user_id}/roles")
    def update_roles(
        target_user_id: int, body: RoleUpdate, db: Session = Depends(get_db),
        user: User = Depends(require_roles("admin")),
    ):
        new_roles = set(body.roles)
        if not new_roles:
            raise HTTPException(status_code=422, detail="用户至少需要一个角色")
        if not 1 <= target_user_id <= 2**63 - 1:
            raise HTTPException(status_code=404, detail="用户不存在")

        lock_admin_account_edit(db, user)
        target = db.get(User, target_user_id)
        if not target:
            raise HTTPException(status_code=404, detail="用户不存在")
        old_roles = set(target.roles or ())
        if body.expected_roles is not None and set(body.expected_roles) != old_roles:
            raise HTTPException(status_code=409, detail="该账号的角色已更新，请刷新列表后重试。")
        restricted = (old_roles ^ new_roles) - set(editable_roles_for(user, target))
        if "super_admin" in restricted:
            raise HTTPException(status_code=403, detail="超级管理员角色由部署人员配置。")
        if restricted:
            raise HTTPException(status_code=403, detail="只有超级管理员可授予或移除其他账号的管理员角色。")
        if new_roles != old_roles:
            if not {"admin", "super_admin"} & new_roles and last_usable_administrator(db, target):
                raise HTTPException(409, "至少需要保留一个可登录的真实管理员。")
            if "admin" in (old_roles ^ new_roles):
                clear_setup_token(target)
            target.roles = sorted(new_roles)
            _record_operation(db, user.id, "user.roles.update", "user", target.id, details={
                "old_roles": sorted(old_roles), "new_roles": target.roles,
            })
            db.commit()
        return serialize_user(target)

    @app.patch("/api/admin/users/{target_user_id}/status")
    def update_account_status(
        target_user_id: int, body: AccountStatusUpdate, db: Session = Depends(get_db),
        user: User = Depends(require_roles("admin")),
    ):
        if not 1 <= target_user_id <= 2**63 - 1:
            raise HTTPException(status_code=404, detail="用户不存在")
        lock_admin_account_edit(db, user)
        target = db.get(User, target_user_id)
        if not target:
            raise HTTPException(status_code=404, detail="用户不存在")
        if not can_manage_account_status(user, target):
            if has_role(target, "super_admin"):
                raise HTTPException(status_code=403, detail="超级管理员账号状态由部署人员维护。")
            if target.id == user.id:
                raise HTTPException(status_code=403, detail="请由超级管理员处理当前账号的状态。")
            raise HTTPException(status_code=403, detail="只有超级管理员可启用或停用管理员账号。")

        if target.active == body.active:
            return account_for_admin(user, target)
        if body.expected_version is not None and body.expected_version != target.session_version:
            raise HTTPException(status_code=409, detail="账号状态已更新，请刷新列表后重试。")
        if not body.active and last_usable_administrator(db, target):
            raise HTTPException(409, "至少需要保留一个可登录的真实管理员。")
        old_active = target.active
        target.active = body.active
        if not target.active:
            clear_setup_token(target)
        target.session_version += 1
        _record_operation(db, user.id, "user.status.update", "user", target.id, details={
            "old_active": old_active, "new_active": target.active, "reason": body.reason,
        })
        db.commit()
        return account_for_admin(user, target)

    @app.get("/api/admin/scoring-config")
    def read_score_config(version: str | None = None, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
        weights, rule_version = get_score_config(db, version)
        result = {"weights": weights, "version": rule_version, "formula": score_formula(weights)}
        if version is None:
            keys = db.scalars(select(SystemSetting.key).where(SystemSetting.key.startswith(ARCHIVE_SCORE_PREFIX, autoescape=True)))
            archived = {key.removeprefix(ARCHIVE_SCORE_PREFIX) for key in keys}
            archived.add(DEFAULT_RULE_VERSION)
            result["archived_versions"] = sorted(
                (item for item in archived if item != rule_version and re.fullmatch(RULE_VERSION_PATTERN, item)),
                key=lambda item: int(item[1:-2]), reverse=True,
            )
        return result

    @app.put("/api/admin/scoring-config")
    def update_score_config(body: ScoreConfigUpdate, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
        weights = {"A": body.A, "S": body.S, "T": body.T, "D": body.D}
        if not body.confirmed:
            raise HTTPException(422, "请确认启用新的评分规则。")
        if not valid_score_weights(weights):
            raise HTTPException(422, "A/S/T/D 权重需为 0 到 1 的有限数值，合计需为 1.0（容差 0.0001）。")

        stale = "评分规则已由其他请求更新，请重新加载当前版本后确认。"
        current = db.scalar(select(SystemSetting).where(SystemSetting.key == ACTIVE_SCORE_KEY))
        old_weights, old_version = get_score_config(db)
        if old_version != body.expected_version:
            raise HTTPException(409, stale)
        next_version = f"V{int(old_version[1:-2]) + 1}.0"
        now = utcnow()
        if current is None:
            db.add(SystemSetting(key=ACTIVE_SCORE_KEY, value=weights, version=next_version,
                                 updated_by=user.id, updated_at=now))
            try:
                db.flush()
            except IntegrityError as error:
                db.rollback()
                raise HTTPException(409, stale) from error
        else:
            changed = db.execute(update(SystemSetting).where(
                SystemSetting.key == ACTIVE_SCORE_KEY, SystemSetting.version == old_version,
            ).values(value=weights, version=next_version, updated_by=user.id, updated_at=now)
              .execution_options(synchronize_session=False))
            if changed.rowcount != 1:
                raise HTTPException(409, stale)

        archive_key = f"{ARCHIVE_SCORE_PREFIX}{old_version}"
        next_archive_key = f"{ARCHIVE_SCORE_PREFIX}{next_version}"
        existing = {row.key: row for row in db.scalars(select(SystemSetting).where(
            SystemSetting.key.in_([archive_key, next_archive_key]),
        ))}
        archive = existing.get(archive_key)
        if next_archive_key in existing or (archive and (
            archive.version != old_version or not valid_score_weights(archive.value) or archive.value != old_weights
        )):
            raise ScoreRuleError(503, "评分规则归档存在冲突，请联系管理员。")
        if archive is None:
            db.add(SystemSetting(key=archive_key, value=old_weights, version=old_version,
                                 updated_by=current.updated_by if current else None,
                                 updated_at=current.updated_at if current else now))
        _record_operation(db, user.id, "scoring_config.update", "system_setting", ACTIVE_SCORE_KEY,
                          details={"old_weights": old_weights, "old_version": old_version,
                                   "new_weights": weights, "new_version": next_version})
        db.commit()
        return {"weights": weights, "version": next_version, "formula": score_formula(weights), "message": "评分规则已更新。"}

    @app.get("/api/admin/logs/{operation_id}/domain-history")
    def admin_domain_history(operation_id: int, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
        row = db.get(OperationLog, operation_id)
        if not row:
            raise HTTPException(404, "日志不存在")
        if not (row.details or {}).get("_domain_ref"):
            raise HTTPException(404, "无单独保存的历史依据")
        return {"id": row.id, "actor_id": row.actor_id, "action": row.action, "target_type": row.target_type,
                "target_id": row.target_id, "created_at": _iso(row.created_at), "details": domain_details(db, row)}

    @app.get("/api/admin/logs")
    def list_operation_logs(
        limit: int = Query(100, ge=1, le=500),
        target_type: Literal["experience", "source", "feedback", "user", "system_setting", "course", "course_application", "maintenance_candidate"] | None = None,
        target_id: str | None = Query(None, max_length=80),
        operation_id: int | None = Query(None, ge=1, le=2**63 - 1),
        db: Session = Depends(get_db), user: User = Depends(require_roles("admin")),
    ):
        operations = select(OperationLog)
        reviews = select(ReviewLog)
        if target_type is not None:
            operations = operations.where(OperationLog.target_type == target_type)
        if target_id and target_id.strip():
            target_id = target_id.strip()
            operations = operations.where(OperationLog.target_id == target_id)
            reviews = reviews.where(cast(ReviewLog.experience_id, String) == target_id)
        if operation_id is not None:
            operations = operations.where(OperationLog.id == operation_id)
        operation_rows = db.scalars(
            operations.order_by(OperationLog.created_at.desc(), OperationLog.id.desc()).limit(limit + 1)
        ).all()
        review_rows = []
        if operation_id is None and target_type in {None, "experience"}:
            review_rows = db.scalars(
                reviews.order_by(ReviewLog.created_at.desc(), ReviewLog.id.desc()).limit(limit + 1)
            ).all()
        return {
            "operation_logs": [
                {"id": row.id, "actor_id": row.actor_id, "action": row.action, "target_type": row.target_type,
                 "target_id": row.target_id, "result": row.result, "details": audit_details(row.action, operation_audit_details(row)), "created_at": _iso(row.created_at)}
                for row in operation_rows[:limit]
            ],
            "review_logs": [
                {"id": row.id, "reviewer_id": row.reviewer_id, "experience_id": row.experience_id,
                 "action": row.action, "reason": "",
                 "created_at": _iso(row.created_at)}
                for row in review_rows[:limit]
            ],
            "limit": limit,
            "has_more": {"operation_logs": len(operation_rows) > limit, "review_logs": len(review_rows) > limit},
        }

    return app

app = create_app()
