"""Process protected recovery execution tasks."""

import asyncio
import logging
import platform
import uuid

from typing import Any

from celery.exceptions import Reject
from app.services.outbox_service import outbox_service
from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.cache.redis_client import (
    close_redis_connection,
)

from app.messaging.queue_config import (
    EXECUTE_RECOVERY_TASK,
    RECOVERY_EXECUTION_QUEUE,
    RECOVERY_EXECUTION_ROUTING_KEY,
)

from app.repositories.task_execution_repository import (
    task_execution_repository,
)

from app.repositories.task_outbox_repository import (
    task_outbox_repository,
)

from app.repositories.recovery_execution_repository import (
    validate_payment_id,
    validate_stored_execution,
    SAFETY_FLAGS,
)

from app.services.recovery_execution_storage_service import (
    recovery_execution_storage_service,
)

from app.tasks.base_task import BasePaymentTask

from app.tasks.retry_policy import (
    MAX_EXECUTION_ATTEMPTS,
    MAX_DELIVERY_RETRIES,
    LOCK_RETRY_DELAY_SECONDS,
    calculate_retry_delay,
    is_retryable_error,
)

from app.workers.celery_app import celery_app


logger = logging.getLogger(__name__)


class ExecutionClaimLost(RuntimeError):
    pass


def validate_worker_execution(
    execution: dict[str, Any],
    *,
    payment_id: str,
    decision_id: uuid.UUID,
) -> None:

    validate_stored_execution(execution)

    if execution["payment_id"] != payment_id:

        raise ValueError(
            "Execution payment identifier mismatch."
        )

    if execution["decision_id"] != str(decision_id):

        raise ValueError(
            "Execution decision identifier mismatch."
        )

    if execution["execution_source"] != "DATABASE":

        raise ValueError(
            "Invalid execution source."
        )

    if execution["execution_status"] not in {
        "STOPPED",
        "BLOCKED",
    }:

        raise ValueError(
            "Invalid protected execution status."
        )

    if execution["effective_action"] not in {
        "STOP_RETRY",
        "MANUAL_REVIEW",
    }:

        raise ValueError(
            "Live recovery action is not approved."
        )

    if execution["payment_link"] is not None:

        raise ValueError(
            "Payment link execution is disabled."
        )

    if execution["earliest_execution_at"] is not None:

        raise ValueError(
            "Recovery scheduling is disabled."
        )

    if execution["minimum_delay_minutes"] != 0:

        raise ValueError(
            "Recovery execution delay is disabled."
        )

    for field, expected in SAFETY_FLAGS.items():

        value = execution.get(field)

        if isinstance(expected, bool):

            valid = value is expected

        else:

            valid = value == expected

        if not valid:

            raise ValueError(
                f"Unsafe execution field: {field}"
            )


def validate_outbox_identity(
    outbox,
    *,
    task_id: uuid.UUID,
    payment_id: str,
    decision_id: uuid.UUID,
) -> None:

    expected_payload = {
        "payment_id": payment_id,
        "decision_id": str(decision_id),
    }

    if (
        outbox is None
        or outbox.id != task_id
        or outbox.task_name != EXECUTE_RECOVERY_TASK
        or outbox.queue_name != RECOVERY_EXECUTION_QUEUE
        or outbox.routing_key
        != RECOVERY_EXECUTION_ROUTING_KEY
        or outbox.payload != expected_payload
        or outbox.idempotency_key
        != f"recovery_execution:{payment_id}"
        or outbox.status not in {
            "publishing",
            "published",
        }
    ):

        raise ValueError(
            "Invalid recovery execution outbox identity."
        )


async def execute_recovery_task(
    *,
    task_id: uuid.UUID,
    payment_id: str,
    decision_id: uuid.UUID,
) -> dict[str, Any]:

    if platform.system() != "Linux":

        raise RuntimeError(
            "Recovery execution requires Linux worker."
        )

    if not isinstance(task_id, uuid.UUID):

        raise ValueError(
            "Invalid execution task identifier."
        )

    if not isinstance(decision_id, uuid.UUID):

        raise ValueError(
            "Invalid recovery decision identifier."
        )

    validate_payment_id(payment_id)

    try:

        async with AsyncSessionLocal() as session:

            async with session.begin():

                outbox = await (
                    task_outbox_repository.get_by_id(
                        session,
                        task_id,
                    )
                )

                validate_outbox_identity(
                    outbox,
                    task_id=task_id,
                    payment_id=payment_id,
                    decision_id=decision_id,
                )

                status, lock_token, attempts = await (
                    task_execution_repository
                    .claim_execution(
                        session,
                        task_id=task_id,
                        task_name=EXECUTE_RECOVERY_TASK,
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

                    result = await (
                        recovery_execution_storage_service
                        .persist_in_transaction(
                            session,
                            payment_id=payment_id,
                            decision_id=decision_id,
                        )
                    )

                    execution = result["execution"]

                    validate_worker_execution(
                        execution,
                        payment_id=payment_id,
                        decision_id=decision_id,
                    )

                    result_status = execution[
                        "execution_status"
                    ]

                    await (
                        outbox_service
                        .enqueue_recovery_feedback(
                            session,
                            payment_id=payment_id,
                            decision_id=decision_id,
                            execution_id=uuid.UUID(
                                execution["execution_id"]
                            ),
                        )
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

        cache_stored = await (
            recovery_execution_storage_service
            .cache_committed_execution(
                payment_id=payment_id,
                execution=execution,
            )
        )

        return {
            "status": "succeeded",
            "result_status": result_status,
            "execution_id": execution["execution_id"],
            "decision_id": execution["decision_id"],
            "effective_action": execution[
                "effective_action"
            ],
            "created": result["created"],
            "cache_stored": cache_stored,
            "execution_authorized": False,
            "execution_performed": False,
            "gateway_called": False,
            "payment_link_created": False,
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
    name=EXECUTE_RECOVERY_TASK,
    ignore_result=True,
)
def execute_recovery(
    self,
    payment_id: str,
    decision_id: str,
) -> dict[str, Any]:

    if platform.system() != "Linux":

        self.reject_permanently(
            "UnsupportedRecoveryWorkerPlatform"
        )

    try:

        task_id = uuid.UUID(
            str(self.request.id)
        )

        parsed_decision_id = uuid.UUID(
            decision_id
        )

        validate_payment_id(payment_id)

    except (
        ValueError,
        TypeError,
        AttributeError,
    ):

        self.reject_permanently(
            "InvalidRecoveryExecutionIdentifier"
        )

    logger.info(
        "Recovery execution task received: "
        "task_id=%s payment_id=%s decision_id=%s",
        task_id,
        payment_id,
        parsed_decision_id,
    )

    try:

        outcome = asyncio.run(
            execute_recovery_task(
                task_id=task_id,
                payment_id=payment_id,
                decision_id=parsed_decision_id,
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
            "Recovery execution retry scheduled: "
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
                "PermanentRecoveryExecutionFailure",
            )
        )

    logger.info(
        "Recovery execution task completed: "
        "task_id=%s status=%s outcome=%s",
        task_id,
        outcome["status"],
        outcome.get("result_status"),
    )

    return {
        "payment_id": payment_id,
        **outcome,
    }