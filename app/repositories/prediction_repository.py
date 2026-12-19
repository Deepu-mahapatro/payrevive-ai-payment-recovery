"""Manage persistent payment diagnosis records."""

import json
import math

from typing import Any
from uuid import UUID

from sqlalchemy import select, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Payment, Prediction


class PredictionRepository:

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(
        self,
        prediction_id: UUID,
    ) -> Prediction | None:

        return await self.session.get(
            Prediction,
            prediction_id,
        )

    async def get_by_payment_id(
        self,
        payment_id: UUID,
    ) -> Prediction | None:

        statement = select(Prediction).where(
            Prediction.payment_id == payment_id
        )

        result = await self.session.execute(statement)

        return result.scalar_one_or_none()

    async def get_by_razorpay_id(
        self,
        razorpay_payment_id: str,
    ) -> Prediction | None:

        statement = (
            select(Prediction)
            .join(
                Payment,
                Prediction.payment_id == Payment.id,
            )
            .where(
                Payment.razorpay_payment_id
                == razorpay_payment_id
            )
        )

        result = await self.session.execute(statement)

        return result.scalar_one_or_none()

    async def save(
        self,
        *,
        razorpay_payment_id: str,
        input_features: dict[str, Any],
        result: dict[str, Any],
        calibration_version: str | None = None,
    ) -> Prediction:

        if result["payment_id"] != razorpay_payment_id:
            raise ValueError("Payment identifier mismatch")

        if result["automatic_payment_retry_allowed"] is not False:
            raise ValueError("Automatic retry is not allowed")

        if result["recovery_blocked"] is not True:
            raise ValueError("Recovery execution must remain blocked")

        if result["manual_review_required"] is not True:
            raise ValueError("Manual review must remain required")

        payment_statement = (
            select(Payment)
            .where(
                Payment.razorpay_payment_id
                == razorpay_payment_id
            )
            .with_for_update()
        )

        payment_result = await self.session.execute(
            payment_statement
        )

        payment = payment_result.scalar_one_or_none()

        if payment is None:
            raise LookupError("Payment not found")

        if payment.status != "failed":
            raise ValueError("Payment is not failed")

        diagnosis = result.get("diagnosis") or {}

        status = result["diagnosis_status"]

        valid_statuses = {
            "BLOCKED",
            "ACCEPTED",
            "UNCERTAIN",
            "INVALID_INPUT",
            "INFERENCE_FAILED",
            "REQUIRES_VERIFICATION",
        }

        if status not in valid_statuses:
            raise ValueError("Invalid diagnosis status")

        successful = status in {
            "ACCEPTED",
            "UNCERTAIN",
            "REQUIRES_VERIFICATION",
        }

        if diagnosis:
            if diagnosis.get("diagnosis_status") != status:
                raise ValueError("Diagnosis status mismatch")

            if diagnosis.get(
                "automatic_payment_retry_allowed"
            ) is not False:
                raise ValueError("Unsafe diagnosis payload")

        if successful:

            if not calibration_version:
                raise ValueError(
                    "Calibration version is required"
                )

            if diagnosis.get("explanation_status") != "AVAILABLE":
                raise ValueError("Explanation is unavailable")

            if not isinstance(
                diagnosis.get("explanation"),
                dict,
            ):
                raise ValueError("Invalid explanation")

            probabilities = diagnosis.get("probabilities")

            if not isinstance(probabilities, dict):
                raise ValueError("Invalid class probabilities")

            expected_classes = {
                "AUTH_TIMEOUT",
                "BANK_DOWNTIME",
                "INSUFFICIENT_FUNDS",
                "MERCHANT_ERROR",
                "NETWORK_TRANSIENT",
                "PERMANENT_DECLINE",
                "WRONG_CREDENTIALS",
            }

            if set(probabilities) != expected_classes:
                raise ValueError("Invalid probability classes")

            for probability in probabilities.values():
                if (
                    isinstance(probability, bool)
                    or not isinstance(probability, (int, float))
                    or not math.isfinite(probability)
                    or not 0 <= probability <= 1
                ):
                    raise ValueError("Invalid probability value")

            if not math.isclose(
                sum(probabilities.values()),
                1.0,
                rel_tol=0,
                abs_tol=1e-6,
            ):
                raise ValueError("Invalid probability sum")

            predicted_cause = diagnosis.get("predicted_cause")

            if predicted_cause not in probabilities:
                raise ValueError("Invalid predicted cause")

            if not math.isclose(
                probabilities[predicted_cause],
                max(probabilities.values()),
                rel_tol=0,
                abs_tol=1e-8,
            ):
                raise ValueError("Predicted cause mismatch")

            if not math.isclose(
                diagnosis["confidence"],
                probabilities[predicted_cause],
                rel_tol=0,
                abs_tol=1e-8,
            ):
                raise ValueError("Confidence mismatch")

        else:
            for field in (
                "predicted_cause",
                "confidence",
                "probabilities",
                "explanation",
                "normalized_entropy",
                "probability_margin",
            ):
                if diagnosis.get(field) is not None:
                    raise ValueError(
                        "Blocked diagnosis contains prediction data"
                    )

        latency = result["latency_ms"]

        if (
            isinstance(latency, bool)
            or not isinstance(latency, (int, float))
            or not math.isfinite(latency)
            or latency < 0
        ):
            raise ValueError("Invalid diagnosis latency")

        values = {
            "payment_id": payment.id,
            "predicted_cause": diagnosis.get("predicted_cause"),
            "confidence": diagnosis.get("confidence"),
            "confidence_level": diagnosis.get("confidence_level"),
            "class_probabilities": diagnosis.get("probabilities"),
            "normalized_entropy": diagnosis.get("normalized_entropy"),
            "probability_margin": diagnosis.get("probability_margin"),
            "explanation": diagnosis.get("explanation"),
            "input_features": input_features,
            "model_version": diagnosis.get("model_version"),
            "calibration_version": calibration_version,
            "calibration_method": diagnosis.get("calibration_method"),
            "diagnosis_status": status,
            "compatibility": result.get("compatibility"),
            "block_reasons": result["block_reasons"],
            "diagnosis_payload": result.get("diagnosis"),
            "recovery_blocked": True,
            "automatic_payment_retry_allowed": False,
            "manual_review_required": True,
            "latency_ms": float(latency),
        }

        # Reject non-JSON-compatible prediction data.
        json.dumps(
            {
                key: value
                for key, value in values.items()
                if key != "payment_id"
            },
            allow_nan=False,
        )

        statement = insert(Prediction).values(**values)

        statement = (
            statement.on_conflict_do_nothing(
                index_elements=[Prediction.payment_id]
            )
            .returning(Prediction)
        )

        saved = await self.session.execute(statement)

        prediction = saved.scalar_one_or_none()

        if prediction is not None:
            return prediction

        existing = await self.get_by_payment_id(payment.id)

        if existing is None:
            raise RuntimeError(
                "Existing prediction could not be retrieved"
            )

        return existing

    async def list_predictions(
        self,
        *,
        offset: int = 0,
        limit: int = 20,
        diagnosis_status: str | None = None,
    ) -> list[Prediction]:

        if offset < 0 or not 1 <= limit <= 100:
            raise ValueError("Invalid pagination")

        statement = select(Prediction)

        if diagnosis_status is not None:
            statement = statement.where(
                Prediction.diagnosis_status
                == diagnosis_status
            )

        statement = (
            statement.order_by(
                Prediction.created_at.desc(),
                Prediction.id.desc(),
            )
            .offset(offset)
            .limit(limit)
        )

        result = await self.session.execute(statement)

        return list(result.scalars().all())
    async def list_predictions_with_payment_ids(
        self,
        *,
        offset: int = 0,
        limit: int = 20,
        diagnosis_status: str | None = None,
    ) -> list[tuple[Prediction, str]]:

        if offset < 0 or not 1 <= limit <= 100:
            raise ValueError("Invalid pagination")

        statement = (
            select(
                Prediction,
                Payment.razorpay_payment_id,
            )
            .join(
                Payment,
                Prediction.payment_id == Payment.id,
            )
        )

        if diagnosis_status is not None:

            statement = statement.where(
                Prediction.diagnosis_status
                == diagnosis_status
            )

        statement = (
            statement.order_by(
                Prediction.created_at.desc(),
                Prediction.id.desc(),
            )
            .offset(offset)
            .limit(limit)
        )

        result = await self.session.execute(statement)

        return [
            (prediction, payment_id)
            for prediction, payment_id in result.all()
        ]
        
    async def count(
        self,
        *,
        diagnosis_status: str | None = None,
    ) -> int:

        statement = select(
            func.count()
        ).select_from(Prediction)

        if diagnosis_status is not None:
            statement = statement.where(
                Prediction.diagnosis_status
                == diagnosis_status
            )

        result = await self.session.execute(statement)

        return result.scalar_one()


def serialize_prediction(
    prediction: Prediction,
    razorpay_payment_id: str,
) -> dict[str, Any]:

    return {
        "id": str(prediction.id),
        "payment_id": razorpay_payment_id,
        "internal_payment_id": str(prediction.payment_id),
        "predicted_cause": prediction.predicted_cause,
        "confidence": prediction.confidence,
        "confidence_level": prediction.confidence_level,
        "class_probabilities": prediction.class_probabilities,
        "normalized_entropy": prediction.normalized_entropy,
        "probability_margin": prediction.probability_margin,
        "explanation": prediction.explanation,
        "input_features": prediction.input_features,
        "model_version": prediction.model_version,
        "calibration_version": prediction.calibration_version,
        "calibration_method": prediction.calibration_method,
        "diagnosis_status": prediction.diagnosis_status,
        "compatibility": prediction.compatibility,
        "block_reasons": prediction.block_reasons,
        "diagnosis_payload": prediction.diagnosis_payload,
        "recovery_blocked": prediction.recovery_blocked,
        "automatic_payment_retry_allowed": (
            prediction.automatic_payment_retry_allowed
        ),
        "manual_review_required": prediction.manual_review_required,
        "latency_ms": prediction.latency_ms,
        "created_at": prediction.created_at.isoformat(),
        "updated_at": prediction.updated_at.isoformat(),
    }