"""Connect payment features with the ML diagnosis pipeline."""

import logging
import time

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.ml.runtime import initialize_ml_runtime
from app.ml.feature_compatibility import (
    FeatureCompatibilityResult,
    validate_feature_compatibility,
)
from app.ml.diagnosis_pipeline import diagnose_payment

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DiagnosisServiceResult:
    payment_id: str
    diagnosis_status: str
    compatibility: FeatureCompatibilityResult | None
    diagnosis: dict[str, Any] | None
    block_reasons: tuple[str, ...]
    latency_ms: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "payment_id": self.payment_id,
            "diagnosis_status": self.diagnosis_status,
            "compatibility": (
                self.compatibility.to_dict()
                if self.compatibility is not None
                else None
            ),
            "diagnosis": self.diagnosis,
            "block_reasons": list(self.block_reasons),
            "recovery_blocked": True,
            "automatic_payment_retry_allowed": False,
            "manual_review_required": True,
            "latency_ms": self.latency_ms,
        }


class DiagnosisService:
    """Validate features and execute controlled ML diagnosis."""

    @staticmethod
    def validate_payment_id(payment_id: str) -> None:
        if (
            not isinstance(payment_id, str)
            or not payment_id.startswith("pay_")
            or not 5 <= len(payment_id) <= 100
        ):
            raise ValueError("Invalid payment identifier")

    @staticmethod
    def validate_top_features(top_features: int) -> None:
        if (
            isinstance(top_features, bool)
            or not isinstance(top_features, int)
            or not 1 <= top_features <= 14
        ):
            raise ValueError(
                "top_features must be an integer between 1 and 14"
            )

    @staticmethod
    def elapsed_ms(started_at: float) -> float:
        return round(
            (time.perf_counter() - started_at) * 1000,
            3,
        )

    def diagnose_features(
        self,
        payment_id: str,
        features: Mapping[str, Any],
        top_features: int = 5,
    ) -> DiagnosisServiceResult:
        """Execute diagnosis using a supplied feature snapshot."""

        self.validate_payment_id(payment_id)
        self.validate_top_features(top_features)

        started_at = time.perf_counter()
        compatibility = None

        try:
            initialize_ml_runtime()

            compatibility = validate_feature_compatibility(
                features
            )

            if not compatibility.is_compatible:
                logger.warning(
                    "Diagnosis blocked: payment_id=%s, status=%s",
                    payment_id,
                    compatibility.compatibility_status,
                )

                return DiagnosisServiceResult(
                    payment_id=payment_id,
                    diagnosis_status="BLOCKED",
                    compatibility=compatibility,
                    diagnosis=None,
                    block_reasons=(
                        *compatibility.block_reasons,
                        "AUTOMATIC_RECOVERY_NOT_APPROVED",
                    ),
                    latency_ms=self.elapsed_ms(started_at),
                )

            diagnosis = diagnose_payment(
                features,
                top_features=top_features,
            )

            status = diagnosis["diagnosis_status"]

            block_reasons = [
                "AUTOMATIC_RECOVERY_NOT_APPROVED"
            ]

            if status != "ACCEPTED":
                block_reasons.append(
                    diagnosis.get("fallback_reason")
                    or "DIAGNOSIS_NOT_ACCEPTED"
                )

            if diagnosis.get(
                "automatic_payment_retry_allowed"
            ) is not False:
                raise RuntimeError(
                    "Unsafe automatic payment retry flag"
                )

            logger.info(
                "Diagnosis completed: payment_id=%s, status=%s",
                payment_id,
                status,
            )

            return DiagnosisServiceResult(
                payment_id=payment_id,
                diagnosis_status=status,
                compatibility=compatibility,
                diagnosis=diagnosis,
                block_reasons=tuple(block_reasons),
                latency_ms=self.elapsed_ms(started_at),
            )

        except Exception as error:
            logger.error(
                "Diagnosis failed: payment_id=%s, error_type=%s",
                payment_id,
                type(error).__name__,
            )

            return DiagnosisServiceResult(
                payment_id=payment_id,
                diagnosis_status="INFERENCE_FAILED",
                compatibility=compatibility,
                diagnosis=None,
                block_reasons=(
                    "ML_RUNTIME_OR_INFERENCE_FAILURE",
                    "AUTOMATIC_RECOVERY_NOT_APPROVED",
                ),
                latency_ms=self.elapsed_ms(started_at),
            )


diagnosis_service = DiagnosisService()