from dataclasses import dataclass
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]

def _load_dotenv(path: Path) -> None:
    """Small .env loader to keep local setup dependency-light."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value

_load_dotenv(BASE_DIR / ".env")

@dataclass(frozen=True)
class Settings:
    app_name: str = os.getenv("APP_NAME", "校园集体记忆 AI 传承助手")
    app_env: str = os.getenv("APP_ENV", "development")
    app_school_name: str = os.getenv("APP_SCHOOL_NAME", "示范学校（演示环境）")
    database_url: str = os.getenv("DATABASE_URL", f"sqlite:///{(BASE_DIR / 'campus_memory.db').as_posix()}")
    secret_key: str = os.getenv("SECRET_KEY", "local-demo-secret-change-before-deploy")
    token_ttl_hours: int = int(os.getenv("TOKEN_TTL_HOURS", "12"))
    llm_provider: str = os.getenv("LLM_PROVIDER", "openai_compatible").strip().lower()
    llm_primary_id: str = os.getenv("LLM_PRIMARY_ID", "")
    llm_primary_adapter: str = os.getenv("LLM_PRIMARY_ADAPTER", "")
    llm_primary_revision: str = os.getenv("LLM_PRIMARY_REVISION", "")
    llm_primary_group: str = os.getenv("LLM_PRIMARY_QUOTA_GROUP", "")
    llm_primary_prices: str = os.getenv("LLM_PRIMARY_PRICES", "")
    llm_secondary_id: str = os.getenv("LLM_SECONDARY_ID", "secondary")
    llm_secondary_adapter: str = os.getenv("LLM_SECONDARY_ADAPTER", "openai")
    llm_secondary_base_url: str = os.getenv("LLM_SECONDARY_BASE_URL", "")
    llm_secondary_api_key: str = os.getenv("LLM_SECONDARY_API_KEY", "")
    llm_secondary_model: str = os.getenv("LLM_SECONDARY_MODEL", "")
    llm_secondary_revision: str = os.getenv("LLM_SECONDARY_REVISION", "")
    llm_secondary_timeout_seconds: float = float(os.getenv("LLM_SECONDARY_TIMEOUT_SECONDS", "10"))
    llm_secondary_group: str = os.getenv("LLM_SECONDARY_QUOTA_GROUP", "")
    llm_secondary_prices: str = os.getenv("LLM_SECONDARY_PRICES", "")
    llm_max_concurrency: int = int(os.getenv("LLM_MAX_CONCURRENCY", "2"))
    llm_requests_per_minute: int = int(os.getenv("LLM_REQUESTS_PER_MINUTE", "30"))
    llm_breaker_seconds: int = int(os.getenv("LLM_BREAKER_SECONDS", "90"))
    llm_stage_seconds: float = float(os.getenv("LLM_STAGE_SECONDS", "20"))
    llm_review_requests: int = int(os.getenv("LLM_REVIEW_MAX_REQUESTS", "12"))
    llm_daily_cost: int = int(os.getenv("LLM_DAILY_COST_MICRO_CNY", "0"))
    llm_review_cost: int = int(os.getenv("LLM_REVIEW_COST_MICRO_CNY", "0"))
    llm_review_fallback: bool = os.getenv("LLM_REVIEW_FALLBACK", "true").lower() in {"1", "true", "yes", "on"}
    llm_review_approved_primary: str = os.getenv("LLM_REVIEW_APPROVED_PRIMARY", "")
    ai_base_url: str = (os.getenv("LLM_PRIMARY_BASE_URL") or os.getenv("LLM_BASE_URL", os.getenv("AI_BASE_URL", ""))).rstrip("/")
    ai_api_key: str = os.getenv("LLM_PRIMARY_API_KEY") or os.getenv("LLM_API_KEY", os.getenv("AI_API_KEY", ""))
    ai_model: str = os.getenv("LLM_PRIMARY_MODEL") or os.getenv("LLM_MODEL", os.getenv("AI_MODEL", ""))
    qa_embedding_base_url: str = os.getenv("QA_EMBEDDING_BASE_URL", os.getenv("AI_BASE_URL", "")).rstrip("/")
    qa_embedding_api_key: str = os.getenv("QA_EMBEDDING_API_KEY", os.getenv("AI_API_KEY", ""))
    qa_embedding_model: str = os.getenv("QA_EMBEDDING_MODEL", os.getenv("AI_EMBEDDING_MODEL", ""))
    qa_embedding_timeout_seconds: float = float(os.getenv("QA_EMBEDDING_TIMEOUT_SECONDS", os.getenv("AI_TIMEOUT_SECONDS", "20")))
    embedding_provider: str = os.getenv("EMBEDDING_PROVIDER", "none").strip().lower()
    embedding_endpoint: str = os.getenv("EMBEDDING_ENDPOINT", "http://localhost:11434/api/embed")
    embedding_model: str = os.getenv("EMBEDDING_MODEL", "bge-m3:latest")
    embedding_dimensions: int = int(os.getenv("EMBEDDING_DIMENSIONS", "1024"))
    embedding_timeout_seconds: float = float(os.getenv("EMBEDDING_TIMEOUT_SECONDS", "15"))
    ai_course_review: bool = os.getenv("AI_COURSE_REVIEW", "false").lower() in {"1", "true", "yes", "on"}
    ai_feedback_review: bool = os.getenv("AI_FEEDBACK_REVIEW", "false").lower() in {"1", "true", "yes", "on"}
    ai_qa_claim_evidence: bool = os.getenv("AI_QA_CLAIM_EVIDENCE", "false").lower() in {"1", "true", "yes", "on"}
    ai_public_credibility: bool = os.getenv("AI_PUBLIC_CREDIBILITY", "false").lower() in {"1", "true", "yes", "on"}
    ai_workflow_orchestration: bool = os.getenv("AI_WORKFLOW_ORCHESTRATION", "false").lower() in {"1", "true", "yes", "on"}
    ai_feedback_auto_governance: bool = os.getenv("AI_FEEDBACK_AUTO_GOVERNANCE", "false").lower() in {"1", "true", "yes", "on"}
    ai_course_auto_execution: bool = os.getenv("AI_COURSE_AUTO_EXECUTION", "false").lower() in {"1", "true", "yes", "on"}
    ai_review_action_mode: str = os.getenv("AI_REVIEW_ACTION_MODE", "recommend").strip().lower()
    ai_review_credibility: bool = os.getenv("AI_REVIEW_CREDIBILITY", "false").lower() in {"1", "true", "yes", "on"}
    ai_review_mixed: bool = os.getenv("AI_REVIEW_MIXED", "false").lower() in {"1", "true", "yes", "on"}
    ai_review_verify_glm: bool = (os.getenv("AI_REVIEW_VERIFY_LLM") or os.getenv("AI_REVIEW_VERIFY_GLM", "false")).lower() in {"1", "true", "yes", "on"}
    ai_review_shadow: bool = os.getenv("AI_REVIEW_SHADOW", "false").lower() in {"1", "true", "yes", "on"}
    ai_timeout_seconds: float = float(os.getenv("LLM_PRIMARY_TIMEOUT_SECONDS") or os.getenv("LLM_TIMEOUT_SECONDS", os.getenv("AI_TIMEOUT_SECONDS", "10")))
    cors_origins: str = os.getenv("CORS_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000")
    seed_demo_data: bool = os.getenv("SEED_DEMO_DATA", "false" if os.getenv("APP_ENV", "development").lower() == "production" else "true").lower() in {"1", "true", "yes", "on"}

    file_import_enabled: bool = os.getenv("FILE_IMPORT_ENABLED", "true" if os.getenv("APP_ENV", "development").lower() in {"development", "test"} else "false").lower() in {"1", "true", "yes", "on"}
    # Limits on storage and runtime, rather than on document page/word counts.
    attachment_max_mb: int = max(1, int(os.getenv("ATTACHMENT_MAX_MB", "100")))
    attachment_total_mb: int = max(1, int(os.getenv("ATTACHMENT_TOTAL_MB", "300")))
    attachment_max_files: int = max(1, int(os.getenv("ATTACHMENT_MAX_FILES", "10")))
    document_timeout_seconds: int = max(75, int(os.getenv("DOCUMENT_TIMEOUT_SECONDS", "1800")))
    attachment_vision_model: str = os.getenv("ATTACHMENT_VISION_MODEL", "").strip()
    attachment_vision_enabled: bool = os.getenv("ATTACHMENT_VISION_ENABLED", "false").lower() in {"1", "true", "yes", "on"}
    ocr_engine: str = os.getenv("OCR_ENGINE", "auto").strip().lower()
    ocr_executable: str = os.getenv("OCR_EXECUTABLE", "tesseract")
    ocr_languages: str = os.getenv("OCR_LANGUAGES", "chi_sim+eng")

    @property
    def llm_enabled(self) -> bool:
        return self.llm_provider != "none" and bool(self.ai_base_url or self.ai_api_key)


settings = Settings()
