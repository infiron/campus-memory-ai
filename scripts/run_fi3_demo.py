"""Run the connected FI-3 acceptance workflow against a fresh disposable SQLite database."""

import argparse
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
import tempfile
from types import ModuleType


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("answer", "complete"), default="answer")
    parser.add_argument("--serve", action="store_true", help="Open the processed dataset on localhost")
    parser.add_argument("--ollama", action="store_true", help="Use loopback BGE-M3 for ordinary Q&A")
    parser.add_argument("--port", type=int, default=18793)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    directory = Path(tempfile.mkdtemp(prefix="campus-memory-fi3-"))
    db = directory / "demo.sqlite3"
    print(f"FI-3 disposable database: {db}", flush=True)
    sys.path[:0] = [str(root / "backend"), str(root / "backend/tests")]
    # Supply only the test fixture constant. Importing conftest would reset its own database.
    test_config = ModuleType("conftest")
    test_config.SYNTHETIC_PROOF = {}
    sys.modules["conftest"] = test_config
    os.environ.update(
        APP_ENV="test", SEED_DEMO_DATA="true", DATABASE_URL="sqlite:///" + db.as_posix(),
        LLM_PROVIDER="openai_compatible", LLM_PRIMARY_BASE_URL="", LLM_PRIMARY_API_KEY="", LLM_PRIMARY_MODEL="",
        LLM_SECONDARY_BASE_URL="", LLM_SECONDARY_API_KEY="", LLM_SECONDARY_MODEL="",
        LLM_PRIMARY_ID="", LLM_PRIMARY_ADAPTER="openai", LLM_PRIMARY_REVISION="",
        LLM_PRIMARY_PRICES="", LLM_SECONDARY_PRICES="", LLM_DAILY_COST_MICRO_CNY="0",
        LLM_REVIEW_COST_MICRO_CNY="0", LLM_REVIEW_MAX_REQUESTS="12", LLM_REVIEW_APPROVED_PRIMARY="", AI_BASE_URL="http://127.0.0.1:9/mock",
        AI_API_KEY="synthetic", AI_MODEL="glm-4.7-flash", QA_EMBEDDING_BASE_URL="",
        QA_EMBEDDING_API_KEY="", QA_EMBEDDING_MODEL="", LLM_BASE_URL="http://127.0.0.1:9/mock", LLM_API_KEY="synthetic", LLM_MODEL="glm-4.7-flash",
        EMBEDDING_PROVIDER="ollama" if args.ollama else "none",
        EMBEDDING_ENDPOINT="http://localhost:11434/api/embed", EMBEDDING_MODEL="bge-m3:latest",
        EMBEDDING_DIMENSIONS="1024", AI_WORKFLOW_ORCHESTRATION="true", AI_COURSE_REVIEW="true",
        AI_COURSE_AUTO_EXECUTION="true", AI_FEEDBACK_REVIEW="true", AI_FEEDBACK_AUTO_GOVERNANCE="true",
        AI_REVIEW_SHADOW="true", AI_REVIEW_MIXED="true", AI_REVIEW_VERIFY_GLM="true",
        AI_REVIEW_ACTION_MODE="synthetic", AI_REVIEW_CREDIBILITY="true", AI_PUBLIC_CREDIBILITY="true",
        AI_QA_CLAIM_EVIDENCE="true",
    )
    from fastapi.testclient import TestClient
    import pytest
    from app.main import app
    from app.services import llm
    from test_ai_workflow import workflow_token
    from test_fi3_journey import journey

    async def offline(*args, **kwargs):
        raise llm.Unavailable("verification_error")

    # The fixture substitutes deterministic model transports only during the scripted journey.
    llm._request = offline
    with pytest.MonkeyPatch.context() as patch, TestClient(app) as client:
        patch.setattr(llm, "settings", replace(llm.settings, llm_requests_per_minute=600,
                                              llm_primary_group="fi3-local-demo"))
        roles = {role: workflow_token(client, role) for role in ("contributor", "reviewer", "reader", "admin")}
        result = journey((client, roles), patch, governance=args.stage == "complete")
        print(json.dumps(result), flush=True)
    if args.serve:
        import uvicorn
        uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
