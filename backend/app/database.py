from sqlalchemy import JSON, bindparam, create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from .config import settings

class Base(DeclarativeBase):
    pass

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_schema_compatibility() -> None:
    """Add optional fields needed by existing local databases."""
    tables = set(inspect(engine).get_table_names())
    if engine.dialect.name in {"mysql", "mariadb"}:
        from sqlalchemy.dialects.mysql import LONGTEXT
        for table in ("experience_attachment_analyses", "experience_attachment_publications"):
            if table in tables:
                column = next((c for c in inspect(engine).get_columns(table) if c["name"] == "text"), None)
                if column is not None and not isinstance(column["type"], LONGTEXT):
                    with engine.begin() as connection:
                        connection.execute(text(f"ALTER TABLE {table} MODIFY COLUMN text LONGTEXT NOT NULL"))
    if "course_applications" in tables and "demo_data" not in {
        column["name"] for column in inspect(engine).get_columns("course_applications")
    }:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE course_applications ADD COLUMN demo_data BOOLEAN NOT NULL DEFAULT FALSE"))
    if "llm_attempts" in tables and "course_report_id" not in {
        column["name"] for column in inspect(engine).get_columns("llm_attempts")
    }:
        with engine.begin() as connection:
            connection.execute(text(
                "ALTER TABLE llm_attempts ADD COLUMN course_report_id INTEGER REFERENCES course_verification_reports(id)"
            ))
            connection.execute(text("CREATE INDEX ix_llm_attempts_course_report_id ON llm_attempts (course_report_id)"))
    if "llm_attempts" in tables and "feedback_report_id" not in {
        column["name"] for column in inspect(engine).get_columns("llm_attempts")
    }:
        with engine.begin() as connection:
            connection.execute(text(
                "ALTER TABLE llm_attempts ADD COLUMN feedback_report_id INTEGER REFERENCES feedback_verification_reports(id)"
            ))
            connection.execute(text("CREATE INDEX ix_llm_attempts_feedback_report_id ON llm_attempts (feedback_report_id)"))
    if "users" in tables:
        user_columns = {column["name"] for column in inspect(engine).get_columns("users")}
        optional = {
            "session_version": "INTEGER NOT NULL DEFAULT 0",
            "password_setup_pending": "BOOLEAN NOT NULL DEFAULT FALSE",
            "setup_token_digest": "VARCHAR(64)",
            "setup_expires_at": "TIMESTAMP",
        }
        with engine.begin() as connection:
            for column, definition in optional.items():
                if column not in user_columns:
                    connection.execute(text(f"ALTER TABLE users ADD COLUMN {column} {definition}"))
            connection.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_setup_token_digest ON users (setup_token_digest)"
            ))
    if "ai_review_reports" in tables:
        review_columns = {column["name"] for column in inspect(engine).get_columns("ai_review_reports")}
        if "claim_payload" not in review_columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE ai_review_reports ADD COLUMN claim_payload JSON"))
    if "source_records" in tables:
        columns = {column["name"] for column in inspect(engine).get_columns("source_records")}
        with engine.begin() as connection:
            if "link_status" not in columns:
                connection.execute(text("ALTER TABLE source_records ADD COLUMN link_status VARCHAR(40) NOT NULL DEFAULT 'unchecked'"))
            if "link_checked_at" not in columns:
                connection.execute(text("ALTER TABLE source_records ADD COLUMN link_checked_at DATETIME NULL"))
            if "experience_date_reviewed" not in columns:
                connection.execute(text(
                    "ALTER TABLE source_records ADD COLUMN experience_date_reviewed BOOLEAN NOT NULL DEFAULT FALSE"
                ))
            if "claim_review" not in columns:
                connection.execute(text("ALTER TABLE source_records ADD COLUMN claim_review JSON"))
                if {"demo_data", "source_code", "claim_group"} <= columns:
                    from .seed import REFERENCE_CLAIM_REVIEW

                    connection.execute(text(
                        "UPDATE source_records SET claim_review = :review "
                        "WHERE demo_data = TRUE AND source_code IN ('M1', 'M2') AND claim_group = :claim"
                    ).bindparams(bindparam("review", type_=JSON)),
                        {"review": REFERENCE_CLAIM_REVIEW, "claim": REFERENCE_CLAIM_REVIEW["key"]})
            if "quality_review" not in columns:
                connection.execute(text("ALTER TABLE source_records ADD COLUMN quality_review JSON"))
                if {"demo_data", "source_code"} <= columns:
                    from .seed import REFERENCE_QUALITY_REVIEWS

                    load_reference = text(
                        "UPDATE source_records SET quality_review = :review "
                        "WHERE demo_data = TRUE AND source_code = :source_code"
                    ).bindparams(bindparam("review", type_=JSON))
                    connection.execute(load_reference, [
                        {"review": review, "source_code": code} for code, review in REFERENCE_QUALITY_REVIEWS.items()
                    ])
            permission_columns = {
                "permission_basis": "TEXT",
                "permission_basis_url": "VARCHAR(2000)",
                "permission_verified_by": "INTEGER REFERENCES users(id)",
                "permission_verified_at": "TIMESTAMP",
                "registration_request_id": "VARCHAR(32)",
                "registration_request_digest": "VARCHAR(64)",
            }
            for column, definition in permission_columns.items():
                if column not in columns:
                    connection.execute(text(f"ALTER TABLE source_records ADD COLUMN {column} {definition}"))
            if "created_by" in columns:
                connection.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_sources_creator_registration_request "
                    "ON source_records (created_by, registration_request_id)"
                ))
    if "experiences" in tables:
        experience_columns = {column["name"] for column in inspect(engine).get_columns("experiences")}
        with engine.begin() as connection:
            if "ai_review_revision" not in experience_columns:
                connection.execute(text("ALTER TABLE experiences ADD COLUMN ai_review_revision INTEGER NOT NULL DEFAULT 0"))
            if "original_raw_text" not in experience_columns:
                connection.execute(text("ALTER TABLE experiences ADD COLUMN original_raw_text TEXT NOT NULL DEFAULT ''"))
            if "author_visibility" not in experience_columns:
                connection.execute(text("ALTER TABLE experiences ADD COLUMN author_visibility VARCHAR(40) NOT NULL DEFAULT 'anonymous'"))
            if "submitted_at" not in experience_columns:
                connection.execute(text("ALTER TABLE experiences ADD COLUMN submitted_at TIMESTAMP"))
            if "publication_authorized_at" not in experience_columns:
                connection.execute(text("ALTER TABLE experiences ADD COLUMN publication_authorized_at TIMESTAMP"))
            if "create_request_id" not in experience_columns:
                connection.execute(text("ALTER TABLE experiences ADD COLUMN create_request_id VARCHAR(32)"))
            if "experience_date" not in experience_columns:
                connection.execute(text("ALTER TABLE experiences ADD COLUMN experience_date DATE"))
            for column in ("original_metadata", "published_metadata"):
                if column not in experience_columns:
                    connection.execute(text(f"ALTER TABLE experiences ADD COLUMN {column} JSON"))
            connection.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_experiences_submitter_create_request "
                "ON experiences (submitter_id, create_request_id)"
            ))
    if "courses" in tables:
        course_columns = {column["name"] for column in inspect(engine).get_columns("courses")}
        optional = {"department": "VARCHAR(160) NOT NULL DEFAULT ''",
                    "evidence_note": "TEXT NOT NULL DEFAULT ''", "evidence_url": "TEXT NOT NULL DEFAULT ''",
                    "version": "INTEGER NOT NULL DEFAULT 1"}
        with engine.begin() as connection:
            for column, definition in optional.items():
                if column not in course_columns:
                    connection.execute(text(f"ALTER TABLE courses ADD COLUMN {column} {definition}"))
    if "feedback" in tables:
        feedback_columns = {column["name"] for column in inspect(engine).get_columns("feedback")}
        if "resolution_log_id" not in feedback_columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE feedback ADD COLUMN resolution_log_id INTEGER REFERENCES operation_logs(id)"))
        if "user_id" in feedback_columns and "demo_review" not in feedback_columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE feedback ADD COLUMN demo_review BOOLEAN NOT NULL DEFAULT FALSE"))
        if "user_id" in feedback_columns:
            with engine.begin() as connection:
                if "submission_digest" not in feedback_columns:
                    connection.execute(text("ALTER TABLE feedback ADD COLUMN submission_digest VARCHAR(64)"))
                connection.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_feedback_user_submission "
                    "ON feedback (user_id, submission_digest)"
                ))
    if "evidence_links" in tables:
        evidence_columns = {column["name"] for column in inspect(engine).get_columns("evidence_links")}
        with engine.begin() as connection:
            optional = {"timeliness": "JSON", "quality_breakdown": "JSON",
                        "citation_use": "VARCHAR(20)", "scope_note": "TEXT", "citation_snapshot": "JSON"}
            for column, definition in optional.items():
                if column not in evidence_columns:
                    connection.execute(text(f"ALTER TABLE evidence_links ADD COLUMN {column} {definition}"))
    if "answer_records" in tables:
        answer_columns = {column["name"] for column in inspect(engine).get_columns("answer_records")}
        optional = {"course_id": "INTEGER REFERENCES courses(id)", "term": "VARCHAR(80)",
                    "evidence_gap": "BOOLEAN", "helpfulness": "VARCHAR(20)", "deleted_at": "TIMESTAMP",
                    "score_replay": "JSON"}
        with engine.begin() as connection:
            for column, definition in optional.items():
                if column not in answer_columns:
                    connection.execute(text(f"ALTER TABLE answer_records ADD COLUMN {column} {definition}"))
