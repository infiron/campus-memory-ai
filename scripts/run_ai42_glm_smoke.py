"""Run a capped LLM acceptance check for one synthetic AI-4.2 job in a disposable database."""

import argparse
import asyncio
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def run(database_path: Path, profile_slot: str) -> None:
    os.environ.update(APP_ENV="test", SEED_DEMO_DATA="true", AI_REVIEW_SHADOW="true",
                      AI_REVIEW_VERIFY_GLM="true", AI_REVIEW_VERIFY_LLM="true", AI_REVIEW_MIXED="true",
                      AI_REVIEW_ACTION_MODE="recommend", EMBEDDING_PROVIDER="none", LLM_REVIEW_FALLBACK="false",
                      LLM_REVIEW_MAX_REQUESTS="3",
                      DATABASE_URL=f"sqlite:///{database_path.as_posix()}")
    sys.path.insert(0, str(ROOT / "backend"))

    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from app.ai_review_worker import run_worker
    from app.database import SessionLocal, engine
    from app.main import app
    from app.models import AIReviewCheckpoint, Course, Experience, LLMAttempt, SourceRecord, User
    from app.services import llm

    primary, secondary = llm.profiles()
    selected = primary if profile_slot == "primary" else secondary
    if selected is None:
        raise SystemExit(f"Configure the {profile_slot} LLM profile to run its synthetic check.")
    if profile_slot == "primary" and (selected.adapter != "bigmodel" or selected.model != llm.GLM_MODEL):
        raise SystemExit("The primary acceptance check requires BigModel GLM-4.7-Flash.")
    # Evaluate one exact profile independently. The database counts all resumed and failed dispatches.
    original_profiles = llm.profiles
    llm.profiles = lambda: (selected, None)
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
            with SessionLocal() as db:
                attempts = db.scalars(select(LLMAttempt).order_by(LLMAttempt.id)).all()
                requests = len(attempts)
                checkpoint = db.scalar(select(AIReviewCheckpoint))
                if checkpoint:
                    checkpoints = sorted(key for key in checkpoint.completed if not key.startswith("llm_"))
                    print(f"Extraction coverage saved. Validated stages saved: {checkpoints!r}.", flush=True)
                for attempt in attempts:
                    status = f" / HTTP {attempt.http_status}" if attempt.http_status else ""
                    retry = f" / Retry-After {attempt.retry_after_seconds}s" if attempt.retry_after_seconds else ""
                    print(f"{attempt.provider} / {attempt.model} / {attempt.stage} / {attempt.outcome}{status}{retry}",
                          flush=True)
            if payload["state"] != "completed" or payload["reason"] != "verification_finished":
                review = payload.get("report", {}).get("claim_review", {})
                spans = [(row["kind"], row["quote"]) for row in review.get("claims", [])]
                raise SystemExit(f"LLM smoke did not finish after {requests} calls: {payload['state']} / "
                                 f"{payload.get('reason')} / {review.get('verification', {}).get('reason')}. "
                                 f"Synthetic spans: {spans!r}. Unresolved: {review.get('unresolved_quotes', [])!r}")
            claim_review = payload["report"]["claim_review"]
            claims = claim_review["claims"]
            verdicts = {claim["category"]: claim["verification"]["verdict"]
                        for claim in claims if claim["kind"] == "fact"}
            if sorted(claim["kind"] for claim in claims) != ["advice", "fact", "fact", "subjective"]:
                raise SystemExit("Expected two factual claims, one personal experience and one actionable suggestion.")
            if any(claim["quality_status"] != "passed" for claim in claims if claim["kind"] != "fact"):
                raise SystemExit("The selected LLM did not pass the synthetic personal experience and advice checks.")
            if not claim_review["coverage"]["complete"] or claim_review["decision"]["reason"] != "evidence_conflict":
                raise SystemExit("Expected complete extraction coverage and a conflict hold.")
            expected = {"assessment_method": "contradicted", "grade_weight": "single_source_support"}
            if verdicts != expected:
                raise SystemExit(f"LLM smoke returned unexpected verdicts: {verdicts}")
            stages = claim_review["provider_stages"]
            if set(stages) != {"extraction", "batch_1", "quality"} or any(
                item["identity"] != selected.identity or not item["reported_model"] for item in stages.values()
            ):
                raise SystemExit("The report did not record the evaluated provider and model for every stage.")
            if claim_review["decision"]["executed"]:
                raise SystemExit("Synthetic acceptance must use recommendation mode.")
            if requests != 3 or claim_review["verification"]["batches"] != 1:
                raise SystemExit(f"Expected three LLM calls across extraction, one evidence batch, and quality. Got {requests}.")
            print(f"PASS: {selected.provider}/{selected.model}, 3 calls, 4 covered claims, exact citations, advice and experience pass, "
                  "exam contradiction holds, grade weight has one supporting source")
    finally:
        llm.profiles = original_profiles
        engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("primary", "secondary"), default="primary")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="campus-ai42-glm-") as folder:
        run(Path(folder) / "smoke.db", args.profile)
