"""Retrieve persisted payment diagnoses and explanations."""

import asyncio
import logging

from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache.prediction_cache import prediction_cache

from app.services.explanation_adapter_v2 import (
    normalize_explanation,
)
from app.schemas.diagnosis import SHAPExplanation

from app.cache.redis_client import check_redis_connection

from app.core.constants import FAILURE_CAUSES

from app.core.exceptions import ResourceNotFoundError

from app.db.models.payment import Payment
from app.db.session import check_database_connection

from app.messaging.queue_config import (
    PAYMENT_DIAGNOSIS_QUEUE,
)

from app.repositories.prediction_repository import (
    PredictionRepository,
    serialize_prediction,
)

from app.schemas.diagnosis import (
    DiagnosisHealthResponse,
    ExplanationResponse,
    PredictionListResponse,
    PredictionResponse,
    PredictionSummary,
)

from app.schemas.pagination import (
    build_pagination_metadata,
)

from app.workers.celery_app import celery_app


logger = logging.getLogger(__name__)


def order_class_probabilities(
    probabilities: dict[str, float] | None,
) -> dict[str, float] | None:

    if probabilities is None:
        return None

    if set(probabilities) != set(FAILURE_CAUSES):
        raise ValueError(
            "Stored prediction class mapping is invalid"
        )

    return {
        cause: probabilities[cause]
        for cause in FAILURE_CAUSES
    }


def build_prediction_response(
    payload: dict[str, Any],
    *,
    source: str,
) -> PredictionResponse:

    data = dict(payload)

    data["explanation"] = normalize_explanation(
        data.get("explanation"),
        features=data.get("input_features"),
        predicted_cause=data.get("predicted_cause"),
        confidence=data.get("confidence"),
    )

    if data["explanation"] is not None:
        data["explanation"] = (
            SHAPExplanation.model_validate(
                data["explanation"]
            ).model_dump()
        )


    data["class_probabilities"] = (
        order_class_probabilities(
            data.get("class_probabilities")
        )
    )

    data["explanation_status"] = (
        "AVAILABLE"
        if isinstance(data.get("explanation"), dict)
        else "UNAVAILABLE"
    )

    data["source"] = source

    return PredictionResponse.model_validate(data)


class PredictionQueryService:

    async def list_predictions(
        self,
        session: AsyncSession,
        *,
        diagnosis_status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> PredictionListResponse:

        repository = PredictionRepository(session)

        total = await repository.count(
            diagnosis_status=diagnosis_status,
        )

        records = await (
            repository.list_predictions_with_payment_ids(
                diagnosis_status=diagnosis_status,
                limit=limit,
                offset=offset,
            )
        )

        items = [
            PredictionSummary.model_validate(
                serialize_prediction(
                    prediction,
                    payment_id,
                )
            )
            for prediction, payment_id in records
        ]

        pagination = build_pagination_metadata(
            total=total,
            limit=limit,
            offset=offset,
            count=len(items),
        )

        return PredictionListResponse(
            pagination=pagination,
            items=items,
        )

    async def get_prediction_payload(
        self,
        session: AsyncSession,
        *,
        payment_id: str,
    ) -> tuple[dict[str, Any], str]:

        # Verify the payment exists in PostgreSQL.
        statement = select(Payment.id).where(
            Payment.razorpay_payment_id == payment_id
        )

        result = await session.execute(statement)

        if result.scalar_one_or_none() is None:

            raise ResourceNotFoundError(
                "Payment record not found."
            )

        # PostgreSQL remains the authoritative source.
        repository = PredictionRepository(session)

        prediction = await repository.get_by_razorpay_id(
            payment_id
        )

        if prediction is None:

            raise ResourceNotFoundError(
                "Diagnosis record not found for this payment."
            )

        database_payload = serialize_prediction(
            prediction,
            payment_id,
        )

        try:

            cached = await prediction_cache.get_prediction(
                payment_id=payment_id,
            )

            # Reject stale or inconsistent cache records.
            if (
                cached is not None
                and cached == database_payload
            ):

                build_prediction_response(
                    cached,
                    source="redis",
                )

                return cached, "redis"

        except (ValueError, TypeError, ValidationError):

            logger.warning(
                "Invalid prediction cache: payment_id=%s",
                payment_id,
            )

        except Exception as error:

            logger.warning(
                "Prediction cache unavailable: "
                "payment_id=%s error=%s",
                payment_id,
                type(error).__name__,
            )

        # Refresh Redis from a committed database record.
        try:

            await prediction_cache.set_prediction(
                payment_id=payment_id,
                prediction=database_payload,
            )

        except Exception as error:

            logger.warning(
                "Prediction cache refresh failed: "
                "payment_id=%s error=%s",
                payment_id,
                type(error).__name__,
            )

        return database_payload, "database"

    async def get_prediction(
        self,
        session: AsyncSession,
        *,
        payment_id: str,
    ) -> PredictionResponse:

        payload, source = await self.get_prediction_payload(
            session,
            payment_id=payment_id,
        )

        return build_prediction_response(
            payload,
            source=source,
        )

    async def get_explanation(
        self,
        session: AsyncSession,
        *,
        payment_id: str,
    ) -> ExplanationResponse:

        payload, source = await self.get_prediction_payload(
            session,
            payment_id=payment_id,
        )

        explanation = normalize_explanation(
            payload.get("explanation"),
            features=payload.get("input_features"),
            predicted_cause=payload.get("predicted_cause"),
            confidence=payload.get("confidence"),
        )

        available = isinstance(explanation, dict)

        unavailable_reason = None

        if not available:

            diagnosis = (
                payload.get("diagnosis_payload") or {}
            )

            unavailable_reason = (
                diagnosis.get("fallback_reason")
                or "EXPLANATION_NOT_AVAILABLE"
            )

            if payload["diagnosis_status"] == "BLOCKED":

                unavailable_reason = "DIAGNOSIS_BLOCKED"

        return ExplanationResponse.model_validate({
            "prediction_id": payload["id"],
            "payment_id": payment_id,
            "diagnosis_status": payload["diagnosis_status"],
            "predicted_cause": payload["predicted_cause"],
            "confidence": payload["confidence"],
            "explanation_status": (
                "AVAILABLE"
                if available
                else "UNAVAILABLE"
            ),
            "explanation": (
                explanation
                if available
                else None
            ),
            "unavailable_reason": unavailable_reason,
            "block_reasons": payload["block_reasons"],
            "recovery_blocked": payload["recovery_blocked"],
            "automatic_payment_retry_allowed": (
                payload["automatic_payment_retry_allowed"]
            ),
            "manual_review_required": (
                payload["manual_review_required"]
            ),
            "source": source,
        })


def check_diagnosis_queue() -> tuple[bool, bool, int | None]:

    connected = False

    try:

        with celery_app.connection_for_write() as connection:

            connection.ensure_connection(
                max_retries=0,
            )

            connected = True

            channel = connection.channel()

            try:

                queue_info = channel.queue_declare(
                    queue=PAYMENT_DIAGNOSIS_QUEUE,
                    passive=True,
                )

                consumers = int(
                    queue_info.consumer_count
                )

                return True, True, consumers

            finally:

                channel.close()

    except Exception as error:

        logger.warning(
            "Diagnosis queue health check failed: %s",
            type(error).__name__,
        )

        return connected, False, None


async def safe_health_check(
    check,
) -> bool:

    try:

        return bool(
            await asyncio.wait_for(
                check(),
                timeout=5,
            )
        )

    except Exception:

        return False


async def get_diagnosis_health(
    session: AsyncSession,
) -> DiagnosisHealthResponse:

    database_ok, redis_ok, broker_result = (
        await asyncio.gather(
            safe_health_check(
                check_database_connection
            ),
            safe_health_check(
                check_redis_connection
            ),
            asyncio.to_thread(
                check_diagnosis_queue
            ),
        )
    )

    broker_ok, queue_available, consumers = (
        broker_result
    )

    stored_predictions = None

    if database_ok:

        try:

            repository = PredictionRepository(session)

            stored_predictions = await asyncio.wait_for(
                repository.count(),
                timeout=5,
            )

        except Exception:

            database_ok = False

    if not database_ok:

        status = "unavailable"

    elif (
        not redis_ok
        or not broker_ok
        or not queue_available
        or not consumers
    ):

        status = "degraded"

    else:

        status = "healthy"

    return DiagnosisHealthResponse(
        status=status,
        database_status=(
            "connected"
            if database_ok
            else "unavailable"
        ),
        redis_status=(
            "connected"
            if redis_ok
            else "unavailable"
        ),
        rabbitmq_status=(
            "connected"
            if broker_ok
            else "unavailable"
        ),
        diagnosis_queue=PAYMENT_DIAGNOSIS_QUEUE,
        diagnosis_queue_available=queue_available,
        diagnosis_worker_consumers=consumers,
        ml_runtime_status="NOT_VERIFIED",
        ml_execution_environment="Linux",
        api_ml_artifacts_loaded=False,
        stored_predictions=stored_predictions,
        recovery_blocked=True,
        automatic_payment_retry_allowed=False,
        manual_review_required=True,
    )


prediction_query_service = PredictionQueryService()