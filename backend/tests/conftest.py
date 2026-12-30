import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

TEST_DB = Path(__file__).resolve().parent / "test_campus_memory.db"

if TEST_DB.exists():
    TEST_DB.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["APP_ENV"] = "test"
os.environ["SEED_DEMO_DATA"] = "true"
# The app's dotenv loader only fills unset values. Set the complete routing
# and embedding baseline before importing the app so local provider settings
# cannot change mock identities, circuit breakers, fallback or budgets.
os.environ.update(
    LLM_PROVIDER="openai_compatible", LLM_BASE_URL="", LLM_API_KEY="", LLM_MODEL="",
    AI_BASE_URL="", AI_API_KEY="", AI_MODEL="", AI_TIMEOUT_SECONDS="10",
    LLM_PRIMARY_BASE_URL="", LLM_PRIMARY_API_KEY="", LLM_PRIMARY_MODEL="",
    LLM_PRIMARY_ID="", LLM_PRIMARY_ADAPTER="", LLM_PRIMARY_REVISION="",
    LLM_PRIMARY_QUOTA_GROUP="", LLM_PRIMARY_PRICES="", LLM_PRIMARY_TIMEOUT_SECONDS="10",
    LLM_SECONDARY_BASE_URL="", LLM_SECONDARY_API_KEY="", LLM_SECONDARY_MODEL="",
    LLM_SECONDARY_ID="secondary", LLM_SECONDARY_ADAPTER="openai", LLM_SECONDARY_REVISION="",
    LLM_SECONDARY_QUOTA_GROUP="", LLM_SECONDARY_PRICES="", LLM_SECONDARY_TIMEOUT_SECONDS="10",
    LLM_MAX_CONCURRENCY="2", LLM_REQUESTS_PER_MINUTE="30", LLM_BREAKER_SECONDS="90",
    LLM_STAGE_SECONDS="20", LLM_REVIEW_MAX_REQUESTS="12", LLM_DAILY_COST_MICRO_CNY="0",
    LLM_REVIEW_COST_MICRO_CNY="0", LLM_REVIEW_FALLBACK="true", LLM_REVIEW_APPROVED_PRIMARY="",
    QA_EMBEDDING_BASE_URL="", QA_EMBEDDING_API_KEY="", QA_EMBEDDING_MODEL="", QA_EMBEDDING_TIMEOUT_SECONDS="20",
    EMBEDDING_PROVIDER="none", EMBEDDING_ENDPOINT="http://localhost:11434/api/embed",
    EMBEDDING_MODEL="bge-m3:latest", EMBEDDING_DIMENSIONS="1024", EMBEDDING_TIMEOUT_SECONDS="15",
    AI_REVIEW_VERIFY_GLM="false", AI_REVIEW_VERIFY_LLM="false", AI_REVIEW_SHADOW="false",
    AI_REVIEW_ACTION_MODE="recommend", AI_REVIEW_MIXED="false", AI_REVIEW_CREDIBILITY="false",
    AI_PUBLIC_CREDIBILITY="false", AI_QA_CLAIM_EVIDENCE="false",
    AI_COURSE_REVIEW="false", AI_COURSE_AUTO_EXECUTION="false", AI_FEEDBACK_REVIEW="false",
    AI_FEEDBACK_AUTO_GOVERNANCE="false", AI_WORKFLOW_ORCHESTRATION="false",
    FILE_IMPORT_ENABLED="true", ATTACHMENT_MAX_MB="100", ATTACHMENT_TOTAL_MB="300", ATTACHMENT_MAX_FILES="10",
    DOCUMENT_TIMEOUT_SECONDS="1800", ATTACHMENT_VISION_ENABLED="false", ATTACHMENT_VISION_MODEL="", OCR_ENGINE="tesseract", OCR_EXECUTABLE="tesseract", OCR_LANGUAGES="chi_sim+eng",
)

import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.database import engine


SYNTHETIC_PROOF = {
    "permission_grantor": "合成测试授权方",
    "permission_usage": "允许教学测试保存并使用获准内容",
    "permission_reference": "synthetic-authorization-record",
}


@pytest.fixture(scope="session")
def client():
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        engine.dispose()

        if TEST_DB.exists():
            TEST_DB.unlink()


@pytest.fixture
def tokens(client):
    def login(username):
        result = client.post(
            "/api/auth/login",
            json={
                "username": username,
                "password": "demo123!"
            }
        )
        assert result.status_code == 200, result.text
        return {
            "Authorization": f"Bearer {result.json()['access_token']}"
        }

    return login