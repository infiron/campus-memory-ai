"""Run a capped real GLM check for one synthetic AI-4.2 job in a disposable database."""

import asyncio
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def run(database_path: Path) -> None:
    os.environ.update(APP_ENV="test", SEED_DEMO_DATA="true", AI_REVIEW_SHADOW="true",
                      AI_REVIEW_VERIFY_GLM="true", AI_REVIEW_MIXED="true",
                      AI_REVIEW_ACTION_MODE="recommend", EMBEDDING_PROVIDER="none",
                      DATABASE_URL=f"sqlite:///{database_path.as_posix()}")
    sys.path.insert(0, str(ROOT / "backend"))

    from httpx import HTTPStatusError
    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from app.ai_review_worker import run_worker
    from app.database import SessionLocal, engine
    from app.main import app
    from app.models import Course, Experience, SourceRecord, User
    from app.services import ai_review_mixed, ai_review_verification
    from app.services.ai_review_verification import glm_configured

    if not glm_configured():
        raise SystemExit("Set the BigModel endpoint, glm-4.7-flash, and a valid local API key.")
    requests = 0
    chat = ai_review_mixed._chat

    async def capped_chat(*args, **kwargs):
        nonlocal requests
        if requests >= 3:
            raise ValueError("Synthetic GLM smoke request budget exhausted")
        requests += 1
        try:
            return await chat(*args, **kwargs)
        except HTTPStatusError as error:
            response = error.response
            try:
                body = response.json()
            except ValueError:
                body = None
            details = body.get("error") if isinstance(body, dict) else None
            code = str(details.get("code", "")) if isinstance(details, dict) else ""
            retry_after = response.headers.get("Retry-After", "")
            diagnostics = [f"HTTP {response.status_code}", f"request {requests}"]
            if code.isascii() and code.isdecimal() and len(code) <= 8:
                diagnostics.append(f"provider code {code}")
            if retry_after.isascii() and retry_after.isdecimal() and len(retry_after) <= 8:
                diagnostics.append(f"Retry-After {retry_after} seconds")
            print("GLM " + ", ".join(diagnostics) + ".", flush=True)
            raise

    ai_review_mixed._chat = capped_chat
    ai_review_verification._chat = capped_chat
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
                text = "建议先按题型整理错题，因为期末考试采用闭卷笔试。我觉得复习理论部分很吃力。期末成绩占60%。"
                exp = Experience(status="draft", course_id=course.id, submitter_id=user.id, term="2026春",
                                 demo_data=True, raw_text=text, original_raw_text=text)
                db.add(exp)
                db.flush()
                exp_id = exp.id
                db.add(SourceRecord(course_id=course.id, school=course.school, term=exp.term, demo_data=True,
                                    title="合成考试说明", source_code="ai42-glm-smoke", status="active",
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
                review = payload.get("report", {}).get("claim_review", {})
                spans = [(row["kind"], row["quote"]) for row in review.get("claims", [])]
                raise SystemExit(f"GLM smoke did not finish after {requests} calls: {payload['state']} / "
                                 f"{payload.get('reason')} / {review.get('verification', {}).get('reason')}. "
                                 f"Synthetic spans: {spans!r}. Unresolved: {review.get('unresolved_quotes', [])!r}")
            claim_review = payload["report"]["claim_review"]
            claims = claim_review["claims"]
            verdicts = {claim["category"]: claim["verification"]["verdict"]
                        for claim in claims if claim["kind"] == "fact"}
            if sorted(claim["kind"] for claim in claims) != ["advice", "fact", "fact", "subjective"]:
                raise SystemExit("Expected two factual claims, one personal experience and one actionable suggestion.")
            if any(claim["quality_status"] != "passed" for claim in claims if claim["kind"] != "fact"):
                raise SystemExit("GLM did not pass the synthetic personal experience and advice checks.")
            if not claim_review["coverage"]["complete"] or claim_review["decision"]["reason"] != "evidence_conflict":
                raise SystemExit("Expected complete extraction coverage and a conflict hold.")
            expected = {"assessment_method": "contradicted", "grade_weight": "single_source_support"}
            if verdicts != expected:
                raise SystemExit(f"GLM smoke returned unexpected verdicts: {verdicts}")
            if claim_review["verification"]["model"] != "glm-4.7-flash":
                raise SystemExit("The report did not record the approved GLM model.")
            if requests != 3 or claim_review["verification"]["batches"] != 1:
                raise SystemExit(f"Expected three GLM calls across extraction, one evidence batch, and quality. Got {requests}.")
            print("PASS: 3 synthetic GLM calls, 4 covered claims, exact citations, advice and personal experience pass, "
                  "exam contradiction holds, grade weight has one supporting source")
    finally:
        engine.dispose()


if __name__ == "__main__":
    with TemporaryDirectory(prefix="campus-ai42-glm-") as folder:
        run(Path(folder) / "smoke.db")
