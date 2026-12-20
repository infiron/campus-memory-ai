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
os.environ.update(LLM_PROVIDER="openai_compatible", LLM_BASE_URL="", LLM_API_KEY="", LLM_MODEL="",
                  QA_EMBEDDING_MODEL="", EMBEDDING_PROVIDER="none", AI_REVIEW_VERIFY_GLM="false", AI_REVIEW_ACTION_MODE="recommend",
                  AI_REVIEW_MIXED="false", AI_COURSE_REVIEW="false", AI_FEEDBACK_REVIEW="false", AI_COURSE_AUTO_EXECUTION="false", AI_REVIEW_CREDIBILITY="false", AI_REVIEW_VERIFY_LLM="false",
                  LLM_PRIMARY_BASE_URL="", LLM_PRIMARY_API_KEY="", LLM_PRIMARY_MODEL="",
                  LLM_PRIMARY_ID="", LLM_PRIMARY_ADAPTER="", LLM_PRIMARY_REVISION="", LLM_PRIMARY_PRICES="",
                  LLM_SECONDARY_BASE_URL="", LLM_SECONDARY_API_KEY="", LLM_SECONDARY_MODEL="",
                  LLM_DAILY_COST_MICRO_CNY="0", LLM_REVIEW_COST_MICRO_CNY="0")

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