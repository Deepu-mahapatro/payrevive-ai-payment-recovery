"""Run the continuous transactional outbox publisher."""

import asyncio
import logging

from app.db.session import close_database_connection
from app.services.outbox_service import outbox_service


logging.basicConfig(
    level=logging.INFO,
    format=(
        "%(asctime)s | %(levelname)s | "
        "%(name)s | %(message)s"
    ),
)


logger = logging.getLogger(__name__)


POLL_INTERVAL_SECONDS = 2
ERROR_DELAY_SECONDS = 5
BATCH_SIZE = 20


async def run_publisher() -> None:

    logger.info("Outbox publisher started")

    try:

        while True:

            try:

                summary = await (
                    outbox_service.publish_pending(
                        limit=BATCH_SIZE,
                    )
                )

                if summary["processed"] > 0:

                    logger.info(
                        "Publication summary: %s",
                        summary,
                    )

                await asyncio.sleep(
                    POLL_INTERVAL_SECONDS
                )

            except Exception as exc:

                logger.error(
                    "Outbox publisher error: %s",
                    type(exc).__name__,
                )

                await asyncio.sleep(
                    ERROR_DELAY_SECONDS
                )

    finally:

        await close_database_connection()

        logger.info("Outbox publisher stopped")


if __name__ == "__main__":

    try:

        asyncio.run(run_publisher())

    except KeyboardInterrupt:

        logger.info(
            "Publisher shutdown requested"
        )