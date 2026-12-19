"""Process protected recovery feedback tasks."""

import asyncio
import logging
import platform

from typing import Any
from uuid import UUID

from celery.exceptions import Reject

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.cache.redis_client import (
    close_redis_connection,
)

from app.cache.recovery_feedback_cache import (
    validate_feedback_payload,
)

from app.core.feedback_policy import feedback_policy

from app.messaging.queue_config import (
    PROCESS_RECOVERY_FEEDBACK_TASK,
    RECOVERY_FEEDBACK_QUEUE,
    RECOVERY_FEEDBACK_ROUTING_KEY,
)

from app.repositories.recovery_execution_repository import (
    validate_payment_id,
)

from app.repositories.task_execution_repository import (
    task_execution_repository,
)

from app.repositories.task_outbox_repository import (
    task_outbox_repository,
)

from app.services.recovery_feedback_storage_service import (
    recovery_feedback_storage_service,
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


class FeedbackClaimLost(RuntimeError):
    pass


SAFETY_FLAGS = {
    "simulation_only": True,
    "outcome_verified": False,
    "attribution_verified": False,
    "execution_authorized": False,
    "execution_performed": False,
    "learning_allowed": False,
    "feedback_expected": False,
    "posterior_updated": False,
    "deployment_status": "NOT_APPROVED",
    "learning_mode": "DISABLED",
    "feedback_status": "NOT_ELIGIBLE",
}


def validate_worker_feedback(
    feedback: dict[str, Any],
    *,
    payment_id: str,
    decision_id: UUID,
    execution_id: UUID,
) -> None:

    validate_feedback_payload(
        payment_id=payment_id,
        payload=feedback,
    )

    outcome = feedback["outcome"]
    reward = feedback["feedback"]

    for record in (outcome, reward):

        if record["payment_id"] != payment_id:
            raise ValueError(
                "Feedback payment identity mismatch."
            )

        if record["decision_id"] != str(decision_id):
            raise ValueError(
                "Feedback decision identity mismatch."
            )

        if record["execution_id"] != str(execution_id):
            raise ValueError(
                "Feedback execution identity mismatch."
            )

        for field, expected in SAFETY_FLAGS.items():

            value = record.get(field)

            if isinstance(expected, bool):
                valid = value is expected
            else:
                valid = value == expected

            if not valid:
                raise ValueError(
                    f"Unsafe feedback field: {field}"
                )

        if record["reward"] is not None:
            raise ValueError(
                "Reward assignment is disabled."
            )

        if record["recovered_amount_paise"] != 0:
            raise ValueError(
                "Unverified recovery amount."
            )

    if outcome["outcome_source"] != "DATABASE":
        raise ValueError(
            "Invalid feedback outcome source."
        )

    if outcome["outcome_status"] not in {
        "STOPPED",
        "BLOCKED",
    }:
        raise ValueError(
            "Invalid protected outcome status."
        )

    if reward["outcome_id"] != outcome["outcome_id"]:
        raise ValueError(
            "Feedback outcome identity mismatch."
        )

    if reward["reward_assigned"] is not False:
        raise ValueError(
            "Reward assignment is disabled."
        )

    if reward["reward_eligible"] is not False:
        raise ValueError(
            "Reward eligibility is disabled."
        )

    if reward["alpha_increment"] != 0:
        raise ValueError(
            "Alpha updates are disabled."
        )

    if reward["beta_increment"] != 0:
        raise ValueError(
            "Beta updates are disabled."
        )

    if feedback_policy.allows_learning(
        outcome_status=outcome["outcome_status"]
    ):
        raise ValueError(
            "Live learning is not approved."
        )


def validate_outbox_identity(
    outbox,
    *,
    task_id: UUID,
    payment_id: str,
    decision_id: UUID,
    execution_id: UUID,
) -> None:

    expected_payload = {
        "payment_id": payment_id,
        "decision_id": str(decision_id),
        "execution_id": str(execution_id),
    }

    if (
        outbox is None
        or outbox.id != task_id
        or outbox.task_name
        != PROCESS_RECOVERY_FEEDBACK_TASK
        or outbox.queue_name
        != RECOVERY_FEEDBACK_QUEUE
        or outbox.routing_key
        != RECOVERY_FEEDBACK_ROUTING_KEY
        or outbox.payload != expected_payload
        or outbox.idempotency_key
        != f"recovery_feedback:{payment_id}"
        or outbox.status not in {
            "publishing",
            "published",
        }
    ):
        raise ValueError(
            "Invalid recovery feedback outbox identity."
        )


async def process_recovery_feedback_task(
    *,
    task_id: UUID,
    payment_id: str,
    decision_id: UUID,
    execution_id: UUID,
) -> dict[str, Any]:

    if platform.system() != "Linux":
        raise RuntimeError(
            "Recovery feedback requires Linux worker."
        )

    validate_payment_id(payment_id)

    for identifier in (
        task_id,
        decision_id,
        execution_id,
    ):
        if not isinstance(identifier, UUID):
            raise ValueError(
                "Invalid recovery feedback identifier."
            )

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
                    execution_id=execution_id,
                )

                status, lock_token, attempts = await (
                    task_execution_repository
                    .claim_execution(
                        session,
                        task_id=task_id,
                        task_name=(
                            PROCESS_RECOVERY_FEEDBACK_TASK
                        ),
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
                "error": "FeedbackAlreadyFailed",
            }

        if status != "claimed" or lock_token is None:
            raise RuntimeError(
                "Recovery feedback claim unavailable."
            )

        try:

            async with AsyncSessionLocal() as session:

                async with session.begin():

                    result = await (
                        recovery_feedback_storage_service
                        .persist_in_transaction(
                            session,
                            payment_id=payment_id,
                            decision_id=decision_id,
                            execution_id=execution_id,
                        )
                    )

                    feedback = result["data"]

                    validate_worker_feedback(
                        feedback,
                        payment_id=payment_id,
                        decision_id=decision_id,
                        execution_id=execution_id,
                    )

                    result_status = feedback[
                        "feedback"
                    ]["feedback_status"]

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
                        raise FeedbackClaimLost(
                            "Recovery feedback claim lost."
                        )

        except FeedbackClaimLost:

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

        # The database transaction has committed.
        # Cache failures must not reverse task success.

        try:

            cache_stored = await (
                recovery_feedback_storage_service
                .cache_committed_feedback(
                    payment_id=payment_id,
                    feedback=feedback,
                )
            )

        except Exception as error:

            cache_stored = False

            logger.warning(
                "Post-commit feedback caching failed: %s",
                type(error).__name__,
            )

        return {
            "status": "succeeded",
            "result_status": result_status,
            "outcome_id": feedback["outcome"]["outcome_id"],
            "outcome_status": feedback["outcome"]["outcome_status"],
            "feedback_id": feedback["feedback"]["reward_id"],
            "created": result["created"],
            "cache_stored": cache_stored,
            "reward": None,
            "alpha_increment": 0,
            "beta_increment": 0,
            "learning_allowed": False,
            "posterior_updated": False,
            "deployment_status": "NOT_APPROVED",
        }

    finally:

        try:
            await close_redis_connection()
        finally:
            await close_database_connection()


@celery_app.task(
    bind=True,
    base=BasePaymentTask,
    name=PROCESS_RECOVERY_FEEDBACK_TASK,
    ignore_result=True,
)
def process_recovery_feedback(
    self,
    payment_id: str,
    decision_id: str,
    execution_id: str,
) -> dict[str, Any]:

    if platform.system() != "Linux":
        self.reject_permanently(
            "UnsupportedFeedbackWorkerPlatform"
        )

    try:

        task_id = UUID(str(self.request.id))

        parsed_decision_id = UUID(decision_id)

        parsed_execution_id = UUID(execution_id)

        validate_payment_id(payment_id)

    except (
        ValueError,
        TypeError,
        AttributeError,
    ):

        self.reject_permanently(
            "InvalidRecoveryFeedbackIdentifier"
        )

    logger.info(
        "Recovery feedback task received: "
        "task_id=%s payment_id=%s execution_id=%s",
        task_id,
        payment_id,
        parsed_execution_id,
    )

    try:

        outcome = asyncio.run(
            process_recovery_feedback_task(
                task_id=task_id,
                payment_id=payment_id,
                decision_id=parsed_decision_id,
                execution_id=parsed_execution_id,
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
            "Recovery feedback retry scheduled: "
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
                "PermanentRecoveryFeedbackFailure",
            )
        )

    logger.info(
        "Recovery feedback task completed: "
        "task_id=%s status=%s outcome=%s",
        task_id,
        outcome["status"],
        outcome.get("result_status"),
    )

    return {
        "payment_id": payment_id,
        **outcome,
    }