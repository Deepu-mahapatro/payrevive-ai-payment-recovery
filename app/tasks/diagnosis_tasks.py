"""Execute and persist payment diagnosis background tasks."""

import asyncio
import logging
import platform
import uuid

from typing import Any

from celery.exceptions import Reject
from sqlalchemy import select
from app.services.outbox_service import outbox_service
from app.cache.prediction_cache import prediction_cache
from app.cache.redis_client import close_redis_connection

from app.db.models.payment import Payment
from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.messaging.queue_config import DIAGNOSE_PAYMENT_TASK

from app.repositories.prediction_repository import (
    PredictionRepository,
    serialize_prediction,
)

from app.repositories.task_execution_repository import (
    task_execution_repository,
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


async def execute_diagnosis(
    *,
    task_id: uuid.UUID,
    payment_id: str,
) -> dict[str, Any]:

    if platform.system() != "Linux":
        raise RuntimeError(
            "Diagnosis requires the Linux ML worker"
        )

    # Import ML components only inside the Linux worker.
    from app.features.database_features_v2 import (
        extract_database_features_v2,
    )
    from app.services.diagnosis_adapter_v2 import (
        diagnose_for_repository_v2,
        CALIBRATION_VERSION,
    )

    try:

        async with AsyncSessionLocal() as session:

            async with session.begin():

                status, lock_token, attempts = await (
                    task_execution_repository
                    .claim_execution(
                        session,
                        task_id=task_id,
                        task_name=DIAGNOSE_PAYMENT_TASK,
                        payment_id=payment_id,
                    )
                )

        if status == "duplicate":
            return {"status": "duplicate"}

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

        cache_payload = None

        try:

            async with AsyncSessionLocal() as session:

                payment_result = await session.execute(
                    select(Payment).where(
                        Payment.razorpay_payment_id
                        == payment_id
                    )
                )

                payment = (
                    payment_result.scalar_one_or_none()
                )

                if payment is None:
                    raise LookupError(
                        "Payment record not found"
                    )

                repository = PredictionRepository(session)

                existing = await (
                    repository.get_by_razorpay_id(
                        payment_id
                    )
                )

                if payment.status != "failed":

                    features = None
                    result_status = "skipped"

                elif existing is not None:

                    features = None
                    result_status = existing.diagnosis_status

                    cache_payload = serialize_prediction(
                        existing,
                        payment_id,
                    )

                else:

                    features = await extract_database_features_v2(
                        session,
                        payment_id=payment_id,
                    )

                    result_status = "pending"

            diagnosis_result = None
            calibration_version = None

            if features is not None:

                diagnosis_result = diagnose_for_repository_v2(
                    payment_id=payment_id,
                    features=features,
                )

                result_status = diagnosis_result[
                    "diagnosis_status"
                ]

                if result_status == "INFERENCE_FAILED":

                    raise RuntimeError(
                        "MLDiagnosisInferenceFailed"
                    )

                if result_status in {
                    "ACCEPTED",
                    "UNCERTAIN",
                    "REQUIRES_VERIFICATION",
                }:

                    calibration_version = CALIBRATION_VERSION

            # Persist diagnosis and task completion atomically.
            async with AsyncSessionLocal() as session:

                async with session.begin():

                    current_result = await session.execute(
                        select(Payment)
                        .where(
                            Payment.razorpay_payment_id
                            == payment_id
                        )
                        .with_for_update()
                    )

                    current_payment = (
                        current_result.scalar_one_or_none()
                    )

                    if current_payment is None:
                        raise LookupError(
                            "Payment record not found"
                        )

                    if current_payment.status != "failed":

                        result_status = "skipped"
                        cache_payload = None

                    elif diagnosis_result is not None:

                        repository = PredictionRepository(
                            session
                        )

                        prediction = await repository.save(
                            razorpay_payment_id=payment_id,
                            input_features=features,
                            result=diagnosis_result,
                            calibration_version=(
                                calibration_version
                            ),
                        )

                        result_status = (
                            prediction.diagnosis_status
                        )

                        cache_payload = serialize_prediction(
                            prediction,
                            payment_id,
                        )

                    if result_status != "skipped":

                        await (
                            outbox_service
                            .enqueue_recovery_decision(
                                session,
                                payment_id=payment_id,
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
                            "Execution claim was lost"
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

        # Cache only after successful database commit.
        cache_stored = False

        try:

            if cache_payload is not None:

                cache_stored = (
                    await prediction_cache.set_prediction(
                        payment_id=payment_id,
                        prediction=cache_payload,
                    )
                )

            elif result_status == "skipped":

                await prediction_cache.invalidate_prediction(
                    payment_id=payment_id,
                )

        except Exception as error:

            logger.warning(
                "Prediction cache failed: "
                "payment_id=%s error=%s",
                payment_id,
                type(error).__name__,
            )

        return {
            "status": "succeeded",
            "result_status": result_status,
            "cache_stored": cache_stored,
        }

    finally:

        try:
            await close_redis_connection()

        finally:
            await close_database_connection()


@celery_app.task(
    bind=True,
    base=BasePaymentTask,
    name=DIAGNOSE_PAYMENT_TASK,
    ignore_result=True,
)
def diagnose_payment(
    self,
    payment_id: str,
) -> dict[str, Any]:

    if platform.system() != "Linux":

        self.reject_permanently(
            "UnsupportedMLWorkerPlatform"
        )

    try:

        task_id = uuid.UUID(
            str(self.request.id)
        )

    except (ValueError, TypeError):

        self.reject_permanently(
            "InvalidTaskIdentifier"
        )

    logger.info(
        "Diagnosis task received: "
        "task_id=%s payment_id=%s",
        task_id,
        payment_id,
    )

    try:

        outcome = asyncio.run(
            execute_diagnosis(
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
                "PermanentDiagnosisFailure",
            )
        )

    logger.info(
        "Diagnosis task completed: "
        "task_id=%s status=%s",
        task_id,
        outcome["status"],
    )

    return {
        "payment_id": payment_id,
        **outcome,
    }