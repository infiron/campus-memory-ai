"""Run the database-backed synthetic review worker from the backend directory."""

import argparse
import asyncio
import logging

from sqlalchemy.exc import SQLAlchemyError

from .services.ai_review import enroll_fixture, pilot_enabled, process_one

logger = logging.getLogger(__name__)


async def run() -> None:
    while True:
        try:
            if await process_one():
                continue
        except SQLAlchemyError:
            # A claimed job remains recoverable through its lease if its transaction fails.
            logger.warning("AI shadow review database operation failed; retrying")
        await asyncio.sleep(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="Process at most one due job and exit")
    mode.add_argument("--enroll", type=int, metavar="EXPERIENCE_ID",
                      help="Enqueue an already confirmed synthetic fixture and exit")
    args = parser.parse_args()
    if not pilot_enabled():
        parser.error("Enable AI_REVIEW_SHADOW and SEED_DEMO_DATA in development or test.")
    if args.enroll is not None:
        if not enroll_fixture(args.enroll):
            parser.error("Expected an unenrolled, confirmed synthetic fixture with publication authorization.")
        print("Synthetic fixture enrolled.")
        return
    logging.basicConfig(level=logging.INFO)
    asyncio.run(process_one() if args.once else run())


if __name__ == "__main__":
    main()
