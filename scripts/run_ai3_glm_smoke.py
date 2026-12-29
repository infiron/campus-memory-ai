"""Run one real GLM request for a synthetic AI-3 job in a disposable database."""

import asyncio
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def run(database_path: Path) -> None:
    os.environ.update(APP_ENV="test", SEED_DEMO_DATA="true", AI_REVIEW_SHADOW="true",
                      AI_REVIEW_VERIFY_GLM="true", AI_REVIEW_VERIFY_LLM="true", EMBEDDING_PROVIDER="none",
                      LLM_REVIEW_FALLBACK="false", LLM_REVIEW_MAX_REQUESTS="1",
                      DATABASE_URL=f"sqlite:///{database_path.as_posix()}")
    sys.path.insert(0, str(ROOT / "backend"))

    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from app.ai_review_worker import run_worker
    from app.database import SessionLocal, engine
    from app.main import app
    from app.models import Course, Experience, SourceRecord, User
    from app.services.llm import GLM_MODEL, profiles

    primary, _ = profiles()
    if not primary or primary.adapter != "bigmodel" or primary.model != GLM_MODEL:
        raise SystemExit("Set the BigModel endpoint, glm-4.7-flash, and a valid local API key.")
    try:
        with TestClient(app) as client:
            def login(role):
                response = client.post("/api/auth/login", json={"username": f"{role}_demo", "password": "demo123!"})
                response.raise_for_status()
                return {"Authorization": "Bearer " + response.json()["access_token"]}

            owner = login("contributor")
            reviewer = login("reviewer")
            with SessionLocal.begin() as db:
                user = db.scalar(select(User).where(User.username == "contributor_demo"))
                course = db.scalar(select(Course).where(Course.name == "线性代数"))
                text = "期末考试采用闭卷笔试，期末成绩占60%。"
                exp = Experience(status="draft", course_id=course.id, submitter_id=user.id, term="2026春",
                                 demo_data=True, raw_text=text, original_raw_text=text)
                db.add(exp)
                db.flush()
                exp_id = exp.id
                db.add(SourceRecord(course_id=course.id, school=course.school, term=exp.term, demo_data=True,
                                    title="合成考试说明", source_code="ai3-glm-smoke", status="active",
                                    permission="full_text_allowed", content_excerpt="期末考试采用开卷笔试，期末成绩占60%。"))
            path = f"/api/experiences/{exp_id}"
            confirmed = client.post(path + "/confirm", headers=owner,
                                    json={"confirm": True, "publication_authorized": True})
            confirmed.raise_for_status()
            # A single attempt for a single job. Retries stay queued in the disposable database.
            asyncio.run(run_worker(once=True))
            result = client.get(path + "/ai-review", headers=reviewer)
            result.raise_for_status()
            payload = result.json()
            if payload["state"] != "completed" or payload["reason"] != "verification_finished":
                raise SystemExit(f"GLM smoke did not finish: {payload['state']} / {payload.get('reason')}")
            claim_review = payload["report"]["claim_review"]
            verdicts = {claim["category"]: claim["verification"]["verdict"] for claim in claim_review["claims"]}
            expected = {"assessment_method": "contradicted", "grade_weight": "single_source_support"}
            if verdicts != expected:
                raise SystemExit(f"GLM smoke returned unexpected verdicts: {verdicts}")
            if claim_review["verification"]["model"] != "glm-4.7-flash":
                raise SystemExit("The report did not record the approved GLM model.")
            print("PASS: one synthetic GLM call, exact citations accepted, exam format contradicted, weight supported by one source")
    finally:
        engine.dispose()


if __name__ == "__main__":
    with TemporaryDirectory(prefix="campus-ai3-glm-") as folder:
        run(Path(folder) / "smoke.db")
