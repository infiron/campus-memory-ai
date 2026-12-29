"""Run the database-backed synthetic review worker from the backend directory."""

import argparse
import asyncio
import logging

import httpx
from sqlalchemy.exc import SQLAlchemyError

from .config import settings
from .services.ai_review import enroll_fixture, pilot_enabled, process_one
from .services import workflow_queue
from .services.ai_review_mixed import llm_mixed_extractor, llm_mixed_quality
from .services.ai_review_verification import llm_verifier
from .services.llm import profiles
from .services.ollama_embeddings import OllamaEmbeddings

logger = logging.getLogger(__name__)


async def run(provider: OllamaEmbeddings | None = None, **providers) -> None:
    while True:
        try:
            experience = await process_one(embedding_provider=provider, **providers)
            other = await workflow_queue.process_one()
            if experience or other:
                continue
        except SQLAlchemyError:
            # A claimed job remains recoverable through its lease if its transaction fails.
            logger.warning("AI shadow review database operation failed; retrying")
        await asyncio.sleep(1)


async def run_worker(once: bool) -> None:
    if settings.ai_review_action_mode not in {"recommend", "synthetic"}:
        raise ValueError("AI_REVIEW_ACTION_MODE must be recommend or synthetic")
    if settings.embedding_provider not in {"none", "ollama"}:
        raise ValueError("EMBEDDING_PROVIDER must be none or ollama")
    primary, _ = profiles()
    verifier = llm_verifier if settings.ai_review_verify_glm and primary else None
    providers = {"verifier": verifier, "require_llm_approval": True}
    if verifier:
        providers.update(mixed_extractor=llm_mixed_extractor, mixed_quality=llm_mixed_quality)
    if settings.embedding_provider == "none":
        if once:
            if not await process_one(**providers):
                await workflow_queue.process_one()
        else:
            await run(**providers)
        return

    if not 0 < settings.embedding_timeout_seconds <= 15:
        raise ValueError("EMBEDDING_TIMEOUT_SECONDS must be greater than zero and at most 15")
    async with httpx.AsyncClient(timeout=settings.embedding_timeout_seconds, trust_env=False) as client:
        provider = OllamaEmbeddings(client, settings.embedding_endpoint, settings.embedding_model,
                                   settings.embedding_dimensions)
        if once:
            if not await process_one(embedding_provider=provider, **providers):
                await workflow_queue.process_one()
        else:
            await run(provider, **providers)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="Process at most one due job and exit")
    mode.add_argument("--enroll", type=int, metavar="EXPERIENCE_ID",
                      help="Enqueue an already confirmed synthetic fixture and exit")
    args = parser.parse_args()
    if not (pilot_enabled() or workflow_queue.enabled()):
        parser.error("Enable an AI review pilot and SEED_DEMO_DATA in development or test.")
    if args.enroll is not None:
        if not enroll_fixture(args.enroll):
            parser.error("Expected an unenrolled, confirmed synthetic fixture with publication authorization.")
        print("Synthetic fixture enrolled.")
        return
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_worker(args.once))


if __name__ == "__main__":
    main()
