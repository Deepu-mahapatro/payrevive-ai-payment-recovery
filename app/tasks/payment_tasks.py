"""Execute payment failure tasks with durable tracking."""

import asyncio
import logging
import uuid
from typing import Any

from celery.exceptions import Reject
from app.cache.redis_client import close_redis_connection
from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)
from app.messaging.queue_config import (
    PROCESS_PAYMENT_FAILURE_TASK,
)
from app.repositories.task_execution_repository import (
    task_execution_repository,
)
from app.services.task_service import task_service
from app.tasks.base_task import BasePaymentTask
from app.tasks.retry_policy import (
    LOCK_RETRY_DELAY_SECONDS,
    MAX_EXECUTION_ATTEMPTS,
    MAX_DELIVERY_RETRIES,
    calculate_retry_delay,
    is_retryable_error,
)
from app.workers.celery_app import celery_app


logger = logging.getLogger(__name__)


async def execute_payment_failure(
    *,
    task_id: uuid.UUID,
    payment_id: str,
) -> dict[str, Any]:

    try:

        # Claim execution in a short database transaction.
        async with AsyncSessionLocal() as session:

            async with session.begin():

                status, lock_token, attempts = await (
                    task_execution_repository
                    .claim_execution(
                        session,
                        task_id=task_id,
                        task_name=PROCESS_PAYMENT_FAILURE_TASK,
                        payment_id=payment_id,
                    )
                )

        if status == "duplicate":

            return {
                "status": "duplicate",
            }

        if status == "busy":

            return {
                "status": "retry",
                "delay": LOCK_RETRY_DELAY_SECONDS,
            }

        if status == "failed":

            return {
                "status": "failed",
                "error": "ExecutionAlreadyFailed",
            }

        if lock_token is None:

            raise RuntimeError(
                "Execution lock token is missing"
            )

        # Execute the payment processing service.
        try:

            result = await (
                task_service.process_payment_failure(
                    payment_id=payment_id,
                )
            )

        except Exception as exc:

            error_name = type(exc).__name__

            should_retry = (
                is_retryable_error(exc)
                and attempts < MAX_EXECUTION_ATTEMPTS
            )

            async with AsyncSessionLocal() as session:

                async with session.begin():

                    if should_retry:

                        updated = await (
                            task_execution_repository
                            .mark_retrying(
                                session,
                                task_id=task_id,
                                lock_token=lock_token,
                                error=error_name,
                            )
                        )

                    else:

                        updated = await (
                            task_execution_repository
                            .mark_failed(
                                session,
                                task_id=task_id,
                                lock_token=lock_token,
                                error=error_name,
                            )
                        )

            if not updated:

                return {
                    "status": "retry",
                    "delay": LOCK_RETRY_DELAY_SECONDS,
                }

            if should_retry:

                return {
                    "status": "retry",
                    "delay": calculate_retry_delay(
                        attempts
                    ),
                    "error": error_name,
                }

            return {
                "status": "failed",
                "error": error_name,
            }

        # Commit successful execution before acknowledgement.
        async with AsyncSessionLocal() as session:

            async with session.begin():

                updated = await (
                    task_execution_repository
                    .mark_succeeded(
                        session,
                        task_id=task_id,
                        lock_token=lock_token,
                        result_status=result["status"],
                    )
                )

        if not updated:

            return {
                "status": "retry",
                "delay": LOCK_RETRY_DELAY_SECONDS,
            }

        return {
            "status": "succeeded",
            "result_status": result["status"],
        }

    finally:
        try:
            await close_redis_connection()
        finally:
            await close_database_connection()


@celery_app.task(
    bind=True,
    base=BasePaymentTask,
    name=PROCESS_PAYMENT_FAILURE_TASK,
    ignore_result=True,
)
def process_payment_failure(
    self,
    payment_id: str,
) -> dict[str, Any]:

    try:

        task_id = uuid.UUID(
            str(self.request.id)
        )

    except (ValueError, TypeError):

        self.reject_permanently(
            "InvalidTaskIdentifier"
        )

    logger.info(
        "Payment failure task received: "
        "task_id=%s payment_id=%s",
        task_id,
        payment_id,
    )

    try:

        outcome = asyncio.run(
            execute_payment_failure(
                task_id=task_id,
                payment_id=payment_id,
            )
        )

    except Exception as exc:

        if is_retryable_error(exc):

            outcome = {
                "status": "retry",
                "delay": LOCK_RETRY_DELAY_SECONDS,
                "error": type(exc).__name__,
            }

        else:

            self.reject_permanently(
                type(exc).__name__
            )

    status = outcome["status"]

    if status == "retry":

        delay = outcome["delay"]

        if self.request.retries >= MAX_DELIVERY_RETRIES:

            self.reject_permanently(
                "DeliveryRetriesExhausted"
            )

        logger.warning(
            "Payment task retry scheduled: "
            "task_id=%s retry=%s delay=%s",
            task_id,
            self.request.retries + 1,
            delay,
        )

        try:

            raise self.retry(
                countdown=delay,
                max_retries=MAX_DELIVERY_RETRIES,
            )

        except Reject as exc:

            logger.error(
                "Retry publication failed: "
                "task_id=%s",
                task_id,
            )

            raise Reject(
                "RetryPublicationFailed",
                requeue=False,
            ) from exc

    if status == "failed":

        self.reject_permanently(
            outcome.get(
                "error",
                "PermanentExecutionFailure",
            )
        )

    logger.info(
        "Payment failure task completed: "
        "task_id=%s status=%s",
        task_id,
        status,
    )

    return {
        "payment_id": payment_id,
        **outcome,
    }