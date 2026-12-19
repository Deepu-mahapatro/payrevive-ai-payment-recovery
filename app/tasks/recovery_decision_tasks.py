"""Execute protected recovery decision background tasks."""

import asyncio
import logging
import platform
import uuid

from typing import Any

from celery.exceptions import Reject
from app.services.outbox_service import outbox_service
from app.cache.redis_client import (
    close_redis_connection,
)

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.messaging.queue_config import (
    DECIDE_RECOVERY_TASK,
    RECOVERY_DECISION_QUEUE,
    RECOVERY_DECISION_ROUTING_KEY,
)

from app.repositories.recovery_decision_repository import (
    validate_payment_id,
    SAFETY_FLAGS,
)

from app.repositories.task_execution_repository import (
    task_execution_repository,
)

from app.repositories.task_outbox_repository import (
    task_outbox_repository,
)

from app.services.recovery_decision_storage_service import (
    recovery_decision_storage_service,
)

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


class ExecutionClaimLost(RuntimeError):
    pass


def validate_worker_decision(
    decision: dict[str, Any],
    payment_id: str,
) -> None:

    if decision["payment_id"] != payment_id:

        raise ValueError(
            "Recovery payment identifier mismatch."
        )

    if decision["decision_source"] != "DATABASE":

        raise ValueError(
            "Invalid recovery decision source."
        )

    if decision["selected_action"] not in {
        "STOP_RETRY",
        "MANUAL_REVIEW",
    }:

        raise ValueError(
            "Live recovery action not approved."
        )

    if decision["decision_status"] not in {
        "STOP_RETRY",
        "MANUAL_REVIEW_REQUIRED",
        "DECISION_FAILED",
    }:

        raise ValueError(
            "Invalid live recovery decision status."
        )

    for field, expected in SAFETY_FLAGS.items():

        value = decision.get(field)

        if isinstance(expected, bool):

            valid = value is expected

        else:

            valid = value == expected

        if not valid:

            raise ValueError(
                f"Unsafe recovery field: {field}"
            )


async def execute_recovery_decision(
    *,
    task_id: uuid.UUID,
    payment_id: str,
) -> dict[str, Any]:

    if platform.system() != "Linux":

        raise RuntimeError(
            "Recovery decision requires Linux worker."
        )

    validate_payment_id(payment_id)

    try:

        async with AsyncSessionLocal() as session:

            async with session.begin():

                outbox = (
                    await task_outbox_repository
                    .get_by_id(
                        session,
                        task_id,
                    )
                )

                if (
                    outbox is None
                    or outbox.task_name
                    != DECIDE_RECOVERY_TASK
                    or outbox.queue_name
                    != RECOVERY_DECISION_QUEUE
                    or outbox.routing_key
                    != RECOVERY_DECISION_ROUTING_KEY
                    or outbox.payload
                    != {"payment_id": payment_id}
                    or outbox.idempotency_key
                    != f"recovery_decision:{payment_id}"
                    or outbox.status
                    not in {
                        "publishing",
                        "published",
                    }
                ):

                    raise ValueError(
                        "Invalid recovery outbox identity."
                    )

                status, lock_token, attempts = await (
                    task_execution_repository
                    .claim_execution(
                        session,
                        task_id=task_id,
                        task_name=DECIDE_RECOVERY_TASK,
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

        if status != "claimed" or lock_token is None:

            raise RuntimeError(
                "Recovery execution claim unavailable."
            )

        try:

            async with AsyncSessionLocal() as session:

                async with session.begin():

                    result = (
                        await recovery_decision_storage_service
                        .persist_in_transaction(
                            session,
                            payment_id=payment_id,
                        )
                    )

                    decision = result["decision"]

                    validate_worker_decision(
                        decision,
                        payment_id,
                    )

                    result_status = decision[
                        "decision_status"
                    ]

                    await outbox_service.enqueue_recovery_execution(
                        session,
                        payment_id=payment_id,
                        decision_id=uuid.UUID(
                            decision["decision_id"]
                        ),
                    )

                    updated = await (
                        task_execution_repository
                        .mark_succeeded(
                            session,
                            task_id=task_id,
                            lock_token=lock_token,
                            result_status=result_status,
                        )
                    )

                    if not updated:

                        raise ExecutionClaimLost(
                            "Recovery execution claim lost."
                        )

        except ExecutionClaimLost:

            return {
                "status": "retry",
                "delay": LOCK_RETRY_DELAY_SECONDS,
            }

        except Exception as error:

            error_name = type(error).__name__

            should_retry = (
                is_retryable_error(error)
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

        cache_stored = (
            await recovery_decision_storage_service
            .cache_committed_decision(
                payment_id=payment_id,
                decision=decision,
            )
        )

        return {
            "status": "succeeded",
            "result_status": result_status,
            "decision_id": decision["decision_id"],
            "selected_action": decision["selected_action"],
            "created": result["created"],
            "cache_stored": cache_stored,
            "execution_authorized": False,
            "automatic_payment_retry_allowed": False,
        }

    finally:

        try:

            await close_redis_connection()

        finally:

            await close_database_connection()


@celery_app.task(
    bind=True,
    base=BasePaymentTask,
    name=DECIDE_RECOVERY_TASK,
    ignore_result=True,
)
def decide_recovery(
    self,
    payment_id: str,
) -> dict[str, Any]:

    if platform.system() != "Linux":

        self.reject_permanently(
            "UnsupportedRecoveryWorkerPlatform"
        )

    try:

        task_id = uuid.UUID(
            str(self.request.id)
        )

        validate_payment_id(payment_id)

    except (ValueError, TypeError):

        self.reject_permanently(
            "InvalidRecoveryTaskIdentifier"
        )

    logger.info(
        "Recovery decision task received: "
        "task_id=%s payment_id=%s",
        task_id,
        payment_id,
    )

    try:

        outcome = asyncio.run(
            execute_recovery_decision(
                task_id=task_id,
                payment_id=payment_id,
            )
        )

    except Exception as error:

        if is_retryable_error(error):

            outcome = {
                "status": "retry",
                "delay": LOCK_RETRY_DELAY_SECONDS,
                "error": type(error).__name__,
            }

        else:

            self.reject_permanently(
                type(error).__name__
            )

    if outcome["status"] == "retry":

        if self.request.retries >= MAX_DELIVERY_RETRIES:

            self.reject_permanently(
                "DeliveryRetriesExhausted"
            )

        logger.warning(
            "Recovery decision retry scheduled: "
            "task_id=%s delay=%s",
            task_id,
            outcome["delay"],
        )

        try:

            raise self.retry(
                countdown=outcome["delay"],
                max_retries=MAX_DELIVERY_RETRIES,
            )

        except Reject as error:

            raise Reject(
                "RetryPublicationFailed",
                requeue=False,
            ) from error

    if outcome["status"] == "failed":

        self.reject_permanently(
            outcome.get(
                "error",
                "PermanentRecoveryDecisionFailure",
            )
        )

    logger.info(
        "Recovery decision task completed: "
        "task_id=%s status=%s",
        task_id,
        outcome["status"],
    )

    return {
        "payment_id": payment_id,
        **outcome,
    }