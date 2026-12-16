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
    ai_base_url: str = os.getenv("LLM_BASE_URL", os.getenv("AI_BASE_URL", "")).rstrip("/")
    ai_api_key: str = os.getenv("LLM_API_KEY", os.getenv("AI_API_KEY", ""))
    ai_model: str = os.getenv("LLM_MODEL", os.getenv("AI_MODEL", ""))
    qa_embedding_base_url: str = os.getenv("QA_EMBEDDING_BASE_URL", os.getenv("AI_BASE_URL", "")).rstrip("/")
    qa_embedding_api_key: str = os.getenv("QA_EMBEDDING_API_KEY", os.getenv("AI_API_KEY", ""))
    qa_embedding_model: str = os.getenv("QA_EMBEDDING_MODEL", os.getenv("AI_EMBEDDING_MODEL", ""))
    qa_embedding_timeout_seconds: float = float(os.getenv("QA_EMBEDDING_TIMEOUT_SECONDS", os.getenv("AI_TIMEOUT_SECONDS", "20")))
    embedding_provider: str = os.getenv("EMBEDDING_PROVIDER", "none").strip().lower()
    embedding_endpoint: str = os.getenv("EMBEDDING_ENDPOINT", "http://localhost:11434/api/embed")
    embedding_model: str = os.getenv("EMBEDDING_MODEL", "bge-m3:latest")
    embedding_dimensions: int = int(os.getenv("EMBEDDING_DIMENSIONS", "1024"))
    embedding_timeout_seconds: float = float(os.getenv("EMBEDDING_TIMEOUT_SECONDS", "15"))
    ai_review_action_mode: str = os.getenv("AI_REVIEW_ACTION_MODE", "recommend").strip().lower()
    ai_review_mixed: bool = os.getenv("AI_REVIEW_MIXED", "false").lower() in {"1", "true", "yes", "on"}
    ai_review_verify_glm: bool = os.getenv("AI_REVIEW_VERIFY_GLM", "false").lower() in {"1", "true", "yes", "on"}
    ai_review_shadow: bool = os.getenv("AI_REVIEW_SHADOW", "false").lower() in {"1", "true", "yes", "on"}
    ai_timeout_seconds: float = float(os.getenv("LLM_TIMEOUT_SECONDS", os.getenv("AI_TIMEOUT_SECONDS", "20")))
    cors_origins: str = os.getenv("CORS_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000")
    seed_demo_data: bool = os.getenv("SEED_DEMO_DATA", "false" if os.getenv("APP_ENV", "development").lower() == "production" else "true").lower() in {"1", "true", "yes", "on"}

    @property
    def llm_enabled(self) -> bool:
        return self.llm_provider == "openai_compatible" and bool(self.ai_base_url and self.ai_api_key and self.ai_model)


settings = Settings()
