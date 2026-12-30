from datetime import date, datetime, timezone
from sqlalchemy import BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, Text, JSON, UniqueConstraint, false
from sqlalchemy.dialects.mysql import LONGBLOB, LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(256))
    roles: Mapped[list] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    session_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    password_setup_pending: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    setup_token_digest: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True, index=True)
    setup_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    experiences: Mapped[list["Experience"]] = relationship(back_populates="submitter")

class AuthSession(Base):
    __tablename__ = "auth_sessions"

    token_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    session_version: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)


class Course(Base):
    __tablename__ = "courses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    school: Mapped[str] = mapped_column(String(160), index=True)
    code: Mapped[str] = mapped_column(String(40), default="")
    name: Mapped[str] = mapped_column(String(160), index=True)
    default_term: Mapped[str] = mapped_column(String(80), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    experiences: Mapped[list["Experience"]] = relationship(back_populates="course")
    department: Mapped[str] = mapped_column(String(160), default="")
    evidence_note: Mapped[str] = mapped_column(Text, default="")
    evidence_url: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)


class CourseCatalogState(Base):
    __tablename__ = "course_catalog_state"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, default=0)


class CourseApplication(Base):
    __tablename__ = "course_applications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    applicant_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    demo_data: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    school: Mapped[str] = mapped_column(String(160), default="")
    name: Mapped[str] = mapped_column(String(160), default="")
    code: Mapped[str] = mapped_column(String(40), default="")
    department: Mapped[str] = mapped_column(String(160), default="")
    default_term: Mapped[str] = mapped_column(String(80), default="")
    evidence_note: Mapped[str] = mapped_column(Text, default="")
    evidence_url: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(40), default="draft", index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id"), nullable=True, index=True)
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    verification: Mapped[str] = mapped_column(Text, default="")
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decision_note: Mapped[str] = mapped_column(Text, default="")
    decision_stage: Mapped[str] = mapped_column(String(40), default="")
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class CourseOfficialEvidence(Base):
    __tablename__ = "course_official_evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("course_applications.id"), index=True)
    verified_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    facts: Mapped[dict] = mapped_column(JSON)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)


class CourseVerificationReport(Base):
    __tablename__ = "course_verification_reports"
    __table_args__ = (Index("ix_course_verification_application_version", "application_id", "application_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("course_applications.id"))
    application_version: Mapped[int] = mapped_column(Integer)
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    policy: Mapped[str] = mapped_column(String(40))
    fingerprint: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(30))
    result: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class CourseAutomaticAdmission(Base):
    __tablename__ = "course_automatic_admissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("course_applications.id"), unique=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("course_verification_reports.id"), unique=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), unique=True)
    support_ids: Mapped[list[int]] = mapped_column(JSON)
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Experience(Base):
    __tablename__ = "experiences"
    __table_args__ = (Index("uq_experiences_submitter_create_request", "submitter_id", "create_request_id", unique=True),)

    create_request_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    submitter_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    ai_review_revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    term: Mapped[str] = mapped_column(String(80), index=True)
    experience_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    raw_text: Mapped[str] = mapped_column(Text)
    original_raw_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    original_metadata: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    published_metadata: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    author_visibility: Mapped[str] = mapped_column(String(40), default="anonymous", nullable=False)
    difficulty: Mapped[str] = mapped_column(Text, default="未提及")
    assignments: Mapped[str] = mapped_column(Text, default="未提及")
    assessment: Mapped[str] = mapped_column(Text, default="未提及")
    advice: Mapped[str] = mapped_column(Text, default="未提及")
    status: Mapped[str] = mapped_column(String(40), default="draft", index=True)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    publication_authorized_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ai_mode: Mapped[str] = mapped_column(String(40), default="rule-fallback")
    ai_processed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    review_reason: Mapped[str] = mapped_column(Text, default="")
    demo_data: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    course: Mapped[Course] = relationship(back_populates="experiences")
    submitter: Mapped[User] = relationship(back_populates="experiences")
    source: Mapped["SourceRecord | None"] = relationship(back_populates="experience", uselist=False)

class ExperienceAttachment(Base):
    """Private review material; never a public SourceRecord."""
    __tablename__ = "experience_attachments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    experience_id: Mapped[int] = mapped_column(ForeignKey("experiences.id"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    media_type: Mapped[str] = mapped_column(String(120))
    byte_size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    content: Mapped[bytes] = mapped_column(
        LargeBinary().with_variant(LONGBLOB(), "mysql", "mariadb"), deferred=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ExperienceAttachmentAnalysis(Base):
    """Private derived text and optional model hints, never indexed as a source."""
    __tablename__ = "experience_attachment_analyses"

    attachment_id: Mapped[int] = mapped_column(ForeignKey("experience_attachments.id", ondelete="CASCADE"),
                                                  primary_key=True)
    file_sha256: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text().with_variant(LONGTEXT(), "mysql", "mariadb"), default="")
    extraction: Mapped[dict] = mapped_column(JSON, default=dict)
    ocr_language: Mapped[str] = mapped_column(String(12), default="")
    model_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    model_raw_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model_note: Mapped[str | None] = mapped_column(String(80), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ExperienceAttachmentPublication(Base):
    """Immutable contributor-authorized text snapshot; visible only after human approval."""
    __tablename__ = "experience_attachment_publications"

    attachment_id: Mapped[int] = mapped_column(ForeignKey("experience_attachments.id", ondelete="CASCADE"),
                                                  primary_key=True)
    file_sha256: Mapped[str] = mapped_column(String(64))
    text_sha256: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text().with_variant(LONGTEXT(), "mysql", "mariadb"))
    authorized_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class ExperienceAttachmentOriginalPublication(Base):
    """Separate opt-in and human approval for the immutable original bytes."""
    __tablename__ = "experience_attachment_original_publications"

    attachment_id: Mapped[int] = mapped_column(ForeignKey("experience_attachments.id", ondelete="CASCADE"),
                                                  primary_key=True)
    file_sha256: Mapped[str] = mapped_column(String(64))
    text_sha256: Mapped[str] = mapped_column(String(64))
    authorized_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class LLMAdmissionState(Base):
    __tablename__ = "llm_admission_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    breakers: Mapped[dict] = mapped_column(JSON, default=dict)


class LLMAttempt(Base):
    __tablename__ = "llm_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("ai_review_jobs.id"), index=True)
    course_report_id: Mapped[int | None] = mapped_column(ForeignKey("course_verification_reports.id"), index=True)
    feedback_report_id: Mapped[int | None] = mapped_column(ForeignKey("feedback_verification_reports.id"), index=True)
    quota_group: Mapped[str] = mapped_column(String(150), index=True)
    stage: Mapped[str] = mapped_column(String(30))
    model_identity: Mapped[str] = mapped_column(String(64))
    provider: Mapped[str] = mapped_column(String(50))
    model: Mapped[str] = mapped_column(String(150))
    started_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    cost_micro_cny: Mapped[int] = mapped_column(BigInteger)
    outcome: Mapped[str | None] = mapped_column(String(35))
    http_status: Mapped[int | None] = mapped_column(Integer)
    retry_after_seconds: Mapped[int | None] = mapped_column(Integer)


class AIReviewJob(Base):
    __tablename__ = "ai_review_jobs"
    __table_args__ = (
        UniqueConstraint("experience_id", "revision", "policy_version"),
        Index("ix_ai_review_jobs_available", "policy_version", "state", "available_at"),
        Index("ix_ai_review_jobs_lease", "policy_version", "state", "lease_until"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    experience_id: Mapped[int] = mapped_column(ForeignKey("experiences.id"))
    revision: Mapped[int] = mapped_column(Integer)
    submission_version: Mapped[str] = mapped_column(String(64))
    policy_version: Mapped[str] = mapped_column(String(40))
    state: Mapped[str] = mapped_column(String(20), default="queued")
    reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    lease_token: Mapped[str | None] = mapped_column(String(32), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    report: Mapped["AIReviewReport | None"] = relationship()


class AIReviewReport(Base):
    __tablename__ = "ai_review_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("ai_review_jobs.id"), unique=True)
    assessment: Mapped[str] = mapped_column(String(30))
    reason: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(20))
    recommendation: Mapped[str] = mapped_column(String(40))
    model_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    snapshot: Mapped[list[dict]] = mapped_column(JSON)
    findings: Mapped[list[dict]] = mapped_column(JSON)
    claim_payload: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AIClaimScoreReview(Base):
    __tablename__ = "ai_claim_score_reviews"
    __table_args__ = (Index("ix_ai_claim_score_report_claim", "report_id", "claim_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("ai_review_reports.id"), index=True)
    claim_id: Mapped[int] = mapped_column(Integer)
    reviewer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    policy_version: Mapped[str] = mapped_column(String(40))
    inputs: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AICredibilityActivation(Base):
    __tablename__ = "ai_credibility_activations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("source_records.id"), index=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("ai_review_reports.id"))
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    audit_id: Mapped[int] = mapped_column(ForeignKey("operation_logs.id"), unique=True)
    rule_version: Mapped[str] = mapped_column(String(80))
    inputs: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AIAutomatedEvidenceRequest(Base):
    __tablename__ = "ai_automated_evidence_requests"
    __table_args__ = (UniqueConstraint("experience_id", "cycle"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    experience_id: Mapped[int] = mapped_column(ForeignKey("experiences.id"), index=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("ai_review_reports.id"), unique=True)
    cycle: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    replied_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AIPublication(Base):
    __tablename__ = "ai_publications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    experience_id: Mapped[int] = mapped_column(ForeignKey("experiences.id"), index=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("ai_review_reports.id"), unique=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"))
    course_version: Mapped[int] = mapped_column(Integer)
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AIPublicationEvidence(Base):
    __tablename__ = "ai_publication_evidence"

    publication_id: Mapped[int] = mapped_column(ForeignKey("ai_publications.id"), primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("source_records.id"), primary_key=True, index=True)
    origin_id: Mapped[int] = mapped_column(Integer)
    source_updated_at: Mapped[datetime] = mapped_column(DateTime)
    proof_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class AIReviewCheckpoint(Base):
    __tablename__ = "ai_review_checkpoints"

    job_id: Mapped[int] = mapped_column(ForeignKey("ai_review_jobs.id"), primary_key=True)
    plan: Mapped[dict] = mapped_column(JSON)
    completed: Mapped[dict] = mapped_column(JSON, default=dict)


class AIPublicationManifest(Base):
    __tablename__ = "ai_publication_manifests"

    publication_id: Mapped[int] = mapped_column(ForeignKey("ai_publications.id"), primary_key=True)
    factual_claim_count: Mapped[int] = mapped_column(Integer)
    policy_version: Mapped[str] = mapped_column(String(64))


class AIPublicationClaim(Base):
    __tablename__ = "ai_publication_claims"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    publication_id: Mapped[int] = mapped_column(ForeignKey("ai_publication_manifests.publication_id"), index=True)
    claim_id: Mapped[int] = mapped_column(Integer)
    span_start: Mapped[int] = mapped_column(Integer)
    span_end: Mapped[int] = mapped_column(Integer)
    scope: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint("publication_id", "claim_id"),)


class AIPublicationClaimEvidence(Base):
    __tablename__ = "ai_publication_claim_evidence"

    claim_row_id: Mapped[int] = mapped_column(ForeignKey("ai_publication_claims.id"), primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("source_records.id"), primary_key=True, index=True)
    origin_id: Mapped[int] = mapped_column(Integer)
    source_updated_at: Mapped[datetime] = mapped_column(DateTime)
    source_fingerprint: Mapped[str] = mapped_column(String(64))
    proof_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class SourceRecord(Base):
    __tablename__ = "source_records"
    __table_args__ = (Index("uq_sources_creator_registration_request", "created_by", "registration_request_id", unique=True),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_code: Mapped[str] = mapped_column(String(40), unique=True, index=True, default="")
    experience_id: Mapped[int | None] = mapped_column(ForeignKey("experiences.id"), nullable=True, unique=True, index=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(300))
    author: Mapped[str] = mapped_column(String(200), default="")
    organization: Mapped[str] = mapped_column(String(200), default="")
    url: Mapped[str] = mapped_column(Text, default="")
    link_status: Mapped[str] = mapped_column(String(40), default="unchecked", index=True)
    link_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    source_type: Mapped[str] = mapped_column(String(60), default="student_experience")
    school: Mapped[str] = mapped_column(String(160), default="")
    course_name: Mapped[str] = mapped_column(String(160), default="", index=True)
    term: Mapped[str] = mapped_column(String(80), default="")
    claim_group: Mapped[str] = mapped_column(String(180), default="general_course_experience", index=True)
    claim_review: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    quality_review: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    content_excerpt: Mapped[str] = mapped_column(Text, default="")
    permission: Mapped[str] = mapped_column(String(40), default="pending", index=True)
    permission_basis: Mapped[str | None] = mapped_column(Text, nullable=True)
    permission_basis_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    permission_verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    permission_verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(40), default="pending", index=True)
    duplicate_of_id: Mapped[int | None] = mapped_column(ForeignKey("source_records.id"), nullable=True, index=True)
    author_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    official: Mapped[bool] = mapped_column(Boolean, default=False)
    current_official_fact: Mapped[bool] = mapped_column(Boolean, default=False)
    major_course_change: Mapped[bool] = mapped_column(Boolean, default=False)
    unresolved_conflict: Mapped[bool] = mapped_column(Boolean, default=False)
    has_concrete_scenario: Mapped[bool] = mapped_column(Boolean, default=False)
    has_actionable_detail: Mapped[bool] = mapped_column(Boolean, default=False)
    experience_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    experience_date_reviewed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    obtained_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    score_reference_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    registration_request_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    registration_request_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    demo_data: Mapped[bool] = mapped_column(Boolean, default=False)
    withdrawal_reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    experience: Mapped[Experience | None] = relationship(back_populates="source", foreign_keys=[experience_id])
    course: Mapped[Course | None] = relationship()
    permission_verifier: Mapped[User | None] = relationship(foreign_keys=[permission_verified_by])
    duplicate_of: Mapped["SourceRecord | None"] = relationship(remote_side=[id], foreign_keys=[duplicate_of_id])

class SourcePermissionEvidence(Base):
    __tablename__ = "source_permission_evidence"
    __table_args__ = (UniqueConstraint("source_code", "verified_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_code: Mapped[str] = mapped_column(ForeignKey("source_records.source_code"), index=True)
    grantor: Mapped[str | None] = mapped_column(String(200))
    usage: Mapped[str | None] = mapped_column(String(1000))
    locator: Mapped[str] = mapped_column(Text)
    reference: Mapped[str | None] = mapped_column(String(2000))
    basis: Mapped[str | None] = mapped_column(Text)
    basis_url: Mapped[str | None] = mapped_column(String(2000))
    permission: Mapped[str] = mapped_column(String(40))
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime)
    legacy: Mapped[bool] = mapped_column(Boolean, default=False)


class AnswerRecord(Base):
    __tablename__ = "answer_records"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    question: Mapped[str] = mapped_column(Text)
    answer_text: Mapped[str] = mapped_column(Text)
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id"), nullable=True)
    term: Mapped[str | None] = mapped_column(String(80), nullable=True)
    evidence_gap: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    helpfulness: Mapped[str | None] = mapped_column(String(20), nullable=True)
    sufficiency: Mapped[str] = mapped_column(String(40), default="unknown")
    note: Mapped[str] = mapped_column(Text, default="")
    model_mode: Mapped[str] = mapped_column(String(60), default="evidence-template")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    score_replay: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    evidence: Mapped[list["EvidenceLink"]] = relationship(back_populates="answer", cascade="all, delete-orphan")

class EvidenceLink(Base):
    __tablename__ = "evidence_links"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    answer_id: Mapped[int] = mapped_column(ForeignKey("answer_records.id"), index=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("source_records.id"), index=True)
    claim: Mapped[str] = mapped_column(Text, default="")
    stance: Mapped[str] = mapped_column(String(40), default="supports")
    citation_use: Mapped[str | None] = mapped_column(String(20), nullable=True)
    scope_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    relevance_score: Mapped[float] = mapped_column(Float, default=0.0)
    score_a: Mapped[float | None] = mapped_column(Float, nullable=True)
    score_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    score_t: Mapped[float | None] = mapped_column(Float, nullable=True)
    timeliness: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    quality_breakdown: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    score_d: Mapped[float | None] = mapped_column(Float, nullable=True)
    credibility_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    credibility_grade: Mapped[str] = mapped_column(String(40), default="暂不评分")
    rule_version: Mapped[str] = mapped_column(String(40), default="V1.0")
    score_reference_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    citation_snapshot: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    answer: Mapped[AnswerRecord] = relationship(back_populates="evidence")
    source: Mapped[SourceRecord] = relationship()

class ReviewLog(Base):
    __tablename__ = "review_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    reviewer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    experience_id: Mapped[int] = mapped_column(ForeignKey("experiences.id"), index=True)
    action: Mapped[str] = mapped_column(String(40))
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

class ExperienceEvidenceReply(Base):
    __tablename__ = "experience_evidence_replies"
    request_id: Mapped[int] = mapped_column(ForeignKey("review_logs.id"), primary_key=True)
    description: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Feedback(Base):
    __tablename__ = "feedback"
    __table_args__ = (Index("uq_feedback_user_submission", "user_id", "submission_digest", unique=True),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    feedback_code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    target_type: Mapped[str] = mapped_column(String(40))
    target_id: Mapped[int] = mapped_column(Integer)
    category: Mapped[str] = mapped_column(String(60))
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(40), default="pending", index=True)
    handling_note: Mapped[str] = mapped_column(Text, default="")
    handled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    handled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolution_log_id: Mapped[int | None] = mapped_column(ForeignKey("operation_logs.id"), nullable=True)
    submission_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    demo_review: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

class FeedbackCitationContext(Base):
    __tablename__ = "feedback_citation_contexts"

    feedback_id: Mapped[int] = mapped_column(ForeignKey("feedback.id"), primary_key=True)
    answer_id: Mapped[int | None] = mapped_column(ForeignKey("answer_records.id"), index=True)
    evidence_link_id: Mapped[int | None] = mapped_column(ForeignKey("evidence_links.id"))
    snapshot: Mapped[dict] = mapped_column(JSON)


class FeedbackVerificationReport(Base):
    __tablename__ = "feedback_verification_reports"
    __table_args__ = (UniqueConstraint("feedback_id", "fingerprint"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    feedback_id: Mapped[int] = mapped_column(ForeignKey("feedback.id"))
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    fingerprint: Mapped[str] = mapped_column(String(64))
    policy: Mapped[str] = mapped_column(String(50))
    state: Mapped[str] = mapped_column(String(24))
    result: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class FeedbackGovernanceExecution(Base):
    __tablename__ = "feedback_governance_executions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    feedback_id: Mapped[int] = mapped_column(ForeignKey("feedback.id"), index=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("feedback_verification_reports.id"), index=True)
    publication_id: Mapped[int | None] = mapped_column(ForeignKey("ai_publications.id"), index=True)
    cycle: Mapped[int] = mapped_column(Integer)
    execution_key: Mapped[str] = mapped_column(String(64), unique=True)
    action: Mapped[str] = mapped_column(String(32))
    policy: Mapped[str] = mapped_column(String(40))
    target_type: Mapped[str] = mapped_column(String(24))
    target_id: Mapped[int] = mapped_column(Integer)
    target_version: Mapped[str] = mapped_column(String(64))
    result: Mapped[str] = mapped_column(String(24))
    evidence: Mapped[list[dict]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AIWorkflowTask(Base):
    __tablename__ = "ai_workflow_tasks"
    __table_args__ = (
        UniqueConstraint("kind", "target_id", "revision", "policy"),
        Index("ix_ai_workflow_tasks_due", "state", "available_at", "lease_until"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    target_id: Mapped[int] = mapped_column(Integer, index=True)
    revision: Mapped[str] = mapped_column(String(64))
    policy: Mapped[str] = mapped_column(String(40))
    initiated_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    state: Mapped[str] = mapped_column(String(20), default="queued")
    reason: Mapped[str] = mapped_column(String(64), default="")
    report_id: Mapped[int | None] = mapped_column(Integer)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    lease_token: Mapped[str | None] = mapped_column(String(32))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class WorkflowAppeal(Base):
    __tablename__ = "workflow_appeals"
    __table_args__ = (UniqueConstraint("owner_id", "decision_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    decision_id: Mapped[int] = mapped_column(ForeignKey("operation_logs.id"))
    workflow: Mapped[str] = mapped_column(String(20))
    target_id: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str | None] = mapped_column(String(24))
    outcome_reason: Mapped[str | None] = mapped_column(Text)
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class OperationLog(Base):
    __tablename__ = "operation_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(100), index=True)
    target_type: Mapped[str] = mapped_column(String(60))
    target_id: Mapped[str] = mapped_column(String(80), default="")
    result: Mapped[str] = mapped_column(String(40), default="success")
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

class SystemSetting(Base):
    __tablename__ = "system_settings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    version: Mapped[str] = mapped_column(String(40), default="V1.0")
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
