
"""Unified confidence-aware payment diagnosis pipeline."""

import logging
import time

from collections.abc import Mapping
from dataclasses import asdict
from typing import Any

import numpy as np

from app.core.constants import (
    FAILURE_CAUSES,
    EXPLANATION_AVAILABLE,
    EXPLANATION_UNAVAILABLE,
)

from app.core.exceptions import (
    FeatureValidationError,
    DiagnosisError,
)

from app.ml.model_registry import get_model_registry

from app.ml.feature_engineering import (
    validate_payment_features,
)

from app.ml.preprocessor import preprocess_payment
from app.ml.classifier import classify_payment
from app.ml.calibration import calibrate_classification

from app.ml.confidence import (
    evaluate_confidence,
    create_confidence_fallback,
)

from app.ml.explainability import (
    explain_payment,
    validate_top_features,
)


logger = logging.getLogger(__name__)

DEFAULT_TOP_FEATURES = 5


def calculate_latency(start_time: float) -> float:
    """Calculate elapsed processing time in milliseconds."""

    return float(
        (time.perf_counter() - start_time) * 1000
    )


def build_diagnosis_response(
    confidence_result,
    probabilities: dict | None,
    explanation: dict | None,
    model_version: str | None,
    calibration_method: str | None,
    start_time: float,
) -> dict[str, Any]:
    """Build the unified diagnosis response."""

    confidence = asdict(confidence_result)

    # Preserve the original low-confidence diagnosis reason
    if (
        confidence["confidence_level"] == "LOW"
        and confidence["diagnosis_status"] == "UNCERTAIN"
        and confidence["fallback_reason"] is None
    ):
        confidence["fallback_reason"] = (
            "INSUFFICIENT_DIAGNOSIS_RELIABILITY"
        )

    explanation_status = (
        EXPLANATION_AVAILABLE
        if explanation is not None
        else EXPLANATION_UNAVAILABLE
    )

    return {
        "model_version": model_version,
        "calibration_method": calibration_method,
        "predicted_cause": confidence["predicted_cause"],
        "original_predicted_cause": confidence[
            "original_predicted_cause"
        ],
        "prediction_changed_by_calibration": confidence[
            "prediction_changed_by_calibration"
        ],
        "confidence": confidence["confidence"],
        "confidence_level": confidence["confidence_level"],
        "normalized_entropy": confidence[
            "normalized_entropy"
        ],
        "probability_margin": confidence[
            "probability_margin"
        ],
        "probabilities": probabilities,
        "diagnosis_status": confidence["diagnosis_status"],
        "explanation_status": explanation_status,
        "fallback_reason": confidence["fallback_reason"],
        "next_step": confidence["next_step"],
        "recovery_policy_allowed": confidence[
            "recovery_policy_allowed"
        ],
        "automatic_payment_retry_allowed": False,
        "manual_review_required": confidence[
            "manual_review_required"
        ],
        "explanation": explanation,
        "latency_ms": calculate_latency(start_time),
    }


def create_diagnosis_fallback(
    diagnosis_status: str,
    reason: str,
    start_time: float,
    model_version: str | None = None,
    calibration_method: str | None = None,
) -> dict[str, Any]:
    """Return a safe manual-review diagnosis."""

    confidence = create_confidence_fallback(
        diagnosis_status,
        reason,
    )

    response = build_diagnosis_response(
        confidence_result=confidence,
        probabilities=None,
        explanation=None,
        model_version=model_version,
        calibration_method=calibration_method,
        start_time=start_time,
    )

    response.update({
        "predicted_cause": None,
        "original_predicted_cause": None,
        "prediction_changed_by_calibration": None,
        "confidence": None,
        "confidence_level": "LOW",
        "normalized_entropy": None,
        "probability_margin": None,
        "probabilities": None,
        "diagnosis_status": diagnosis_status,
        "explanation_status": EXPLANATION_UNAVAILABLE,
        "fallback_reason": reason,
        "next_step": "MANUAL_REVIEW",
        "recovery_policy_allowed": False,
        "automatic_payment_retry_allowed": False,
        "manual_review_required": True,
        "explanation": None,
    })

    return response


def extract_calibrated_probabilities(
    calibrated,
) -> dict[str, float]:
    """Convert calibrated probabilities into named classes."""

    probabilities = calibrated.probabilities

    if hasattr(probabilities, "columns"):

        if tuple(probabilities.columns) != FAILURE_CAUSES:
            raise DiagnosisError(
                "Calibrated probability class order mismatch"
            )

    values = np.asarray(
        probabilities,
        dtype=np.float64,
    )

    if values.shape != (1, len(FAILURE_CAUSES)):
        raise DiagnosisError(
            "Invalid calibrated probability shape"
        )

    if not np.isfinite(values).all():
        raise DiagnosisError(
            "Non-finite calibrated probabilities"
        )

    if np.any(values < 0) or np.any(values > 1):
        raise DiagnosisError(
            "Calibrated probabilities outside valid range"
        )

    if not np.isclose(
        values[0].sum(),
        1.0,
        rtol=1e-6,
        atol=1e-8,
    ):
        raise DiagnosisError(
            "Calibrated probabilities do not sum to one"
        )

    return {
        cause: float(values[0, index])
        for index, cause in enumerate(FAILURE_CAUSES)
    }


def validate_diagnosis_response(
    response: dict,
) -> None:
    """Validate diagnosis consistency and safety."""

    required_fields = {
        "model_version",
        "calibration_method",
        "predicted_cause",
        "original_predicted_cause",
        "prediction_changed_by_calibration",
        "confidence",
        "confidence_level",
        "normalized_entropy",
        "probability_margin",
        "probabilities",
        "diagnosis_status",
        "explanation_status",
        "fallback_reason",
        "next_step",
        "recovery_policy_allowed",
        "automatic_payment_retry_allowed",
        "manual_review_required",
        "explanation",
        "latency_ms",
    }

    if set(response) != required_fields:
        raise DiagnosisError(
            "Invalid diagnosis response contract"
        )

    if response["automatic_payment_retry_allowed"] is not False:
        raise DiagnosisError(
            "Automatic payment retry must remain disabled"
        )

    for field in (
        "recovery_policy_allowed",
        "manual_review_required",
    ):

        if not isinstance(response[field], bool):
            raise DiagnosisError(
                f"Invalid diagnosis safety flag: {field}"
            )

    latency = response["latency_ms"]

    if not np.isfinite(latency) or latency < 0:
        raise DiagnosisError(
            "Invalid diagnosis latency"
        )

    if response["explanation_status"] == EXPLANATION_UNAVAILABLE:

        if (
            response["explanation"] is not None
            or response["recovery_policy_allowed"]
            or not response["manual_review_required"]
            or response["next_step"] != "MANUAL_REVIEW"
            or response["confidence_level"] != "LOW"
            or response["diagnosis_status"] == "ACCEPTED"
            or not response["fallback_reason"]
        ):
            raise DiagnosisError(
                "Unsafe unavailable explanation response"
            )

        for field in (
            "predicted_cause",
            "original_predicted_cause",
            "prediction_changed_by_calibration",
            "confidence",
            "normalized_entropy",
            "probability_margin",
            "probabilities",
        ):

            if response[field] is not None:
                raise DiagnosisError(
                    f"Unexpected fallback prediction: {field}"
                )

        return

    if response["explanation_status"] != EXPLANATION_AVAILABLE:
        raise DiagnosisError(
            "Unknown explanation status"
        )

    explanation = response["explanation"]

    if not isinstance(explanation, dict):
        raise DiagnosisError(
            "Missing diagnosis explanation"
        )

    predicted_cause = response["predicted_cause"]

    if predicted_cause not in FAILURE_CAUSES:
        raise DiagnosisError(
            "Invalid predicted failure cause"
        )

    original_cause = response["original_predicted_cause"]

    if original_cause not in FAILURE_CAUSES:
        raise DiagnosisError(
            "Invalid original failure cause"
        )

    if (
        response["prediction_changed_by_calibration"]
        != (original_cause != predicted_cause)
    ):
        raise DiagnosisError(
            "Invalid calibration change indicator"
        )

    if explanation["explained_class"] != predicted_cause:
        raise DiagnosisError(
            "Explanation class mismatch"
        )

    probabilities = response["probabilities"]

    if (
        not isinstance(probabilities, dict)
        or tuple(probabilities) != FAILURE_CAUSES
    ):
        raise DiagnosisError(
            "Invalid diagnosis probability mapping"
        )

    values = np.asarray(
        list(probabilities.values()),
        dtype=np.float64,
    )

    if (
        not np.isfinite(values).all()
        or np.any(values < 0)
        or np.any(values > 1)
        or not np.isclose(
            values.sum(),
            1.0,
            rtol=1e-6,
            atol=1e-8,
        )
    ):
        raise DiagnosisError(
            "Invalid diagnosis probabilities"
        )

    expected_cause = FAILURE_CAUSES[
        int(np.argmax(values))
    ]

    if predicted_cause != expected_cause:
        raise DiagnosisError(
            "Predicted cause does not match probabilities"
        )

    if not np.isclose(
        response["confidence"],
        probabilities[predicted_cause],
        rtol=1e-6,
        atol=1e-8,
    ):
        raise DiagnosisError(
            "Diagnosis confidence mismatch"
        )

    expected_entropy = -np.sum(
        values * np.log(
            np.clip(values, 1e-15, 1.0)
        )
    ) / np.log(len(FAILURE_CAUSES))

    sorted_values = np.sort(values)

    expected_margin = (
        sorted_values[-1] - sorted_values[-2]
    )

    if not np.isclose(
        response["normalized_entropy"],
        expected_entropy,
        rtol=1e-6,
        atol=1e-8,
    ):
        raise DiagnosisError(
            "Diagnosis entropy mismatch"
        )

    if not np.isclose(
        response["probability_margin"],
        expected_margin,
        rtol=1e-6,
        atol=1e-8,
    ):
        raise DiagnosisError(
            "Diagnosis probability margin mismatch"
        )

    level = response["confidence_level"]

    if level == "HIGH":

        if (
            response["diagnosis_status"] != "ACCEPTED"
            or not response["recovery_policy_allowed"]
            or response["manual_review_required"]
            or response["next_step"]
            != "RECOVERY_POLICY_EVALUATION"
            or response["fallback_reason"] is not None
        ):
            raise DiagnosisError(
                "Invalid high-confidence routing"
            )

    elif level == "MEDIUM":

        if (
            response["diagnosis_status"]
            != "REQUIRES_VERIFICATION"
            or response["recovery_policy_allowed"]
            or not response["manual_review_required"]
            or response["next_step"]
            != "ADDITIONAL_VERIFICATION"
        ):
            raise DiagnosisError(
                "Invalid medium-confidence routing"
            )

    elif level == "LOW":

        if (
            response["diagnosis_status"] != "UNCERTAIN"
            or response["recovery_policy_allowed"]
            or not response["manual_review_required"]
            or response["next_step"] != "MANUAL_REVIEW"
            or response["fallback_reason"]
            != "INSUFFICIENT_DIAGNOSIS_RELIABILITY"
        ):
            raise DiagnosisError(
                "Invalid low-confidence routing"
            )

    else:

        raise DiagnosisError(
            "Unknown diagnosis confidence level"
        )


def diagnose_payment(
    payment_features: Mapping,
    top_features: int = DEFAULT_TOP_FEATURES,
) -> dict[str, Any]:
    """Diagnose one payment and enforce safe recovery routing."""

    start_time = time.perf_counter()

    model_version = None
    calibration_method = None

    def fallback(status: str, reason: str) -> dict:

        return create_diagnosis_fallback(
            diagnosis_status=status,
            reason=reason,
            start_time=start_time,
            model_version=model_version,
            calibration_method=calibration_method,
        )

    try:

        artifacts = get_model_registry().get_artifacts()

        model_version = artifacts.config.model_version

        calibration_method = (
            artifacts.config.calibration_method
        )

        top_features = validate_top_features(
            top_features
        )

        validated = validate_payment_features(
            payment_features
        )

        processed = preprocess_payment(validated)

        if processed.has_unknown_categories:
            raise FeatureValidationError(
                "Unsupported payment category"
            )

    except FeatureValidationError:

        return fallback(
            "INVALID_INPUT",
            "INVALID_OR_UNSUPPORTED_INPUT",
        )

    except Exception:

        logger.exception(
            "Payment feature preparation failed"
        )

        return fallback(
            "INFERENCE_FAILED",
            "INFERENCE_FAILED",
        )

    try:

        classification = classify_payment(
            validated
        )

        calibrated = calibrate_classification(
            classification
        )

        confidence_results = evaluate_confidence(
            calibrated
        )

        if len(confidence_results) != 1:
            raise DiagnosisError(
                "Unexpected confidence result count"
            )

        confidence = confidence_results[0]

        if confidence.predicted_cause is None:

            return fallback(
                confidence.diagnosis_status,
                confidence.fallback_reason
                or "INFERENCE_FAILED",
            )

        probabilities = extract_calibrated_probabilities(
            calibrated
        )

    except Exception:

        logger.exception(
            "Payment classification or calibration failed"
        )

        return fallback(
            "INFERENCE_FAILED",
            "INFERENCE_FAILED",
        )

    try:

        explanation = explain_payment(
            validated,
            top_features=top_features,
        )

        if not explanation.is_available:

            return fallback(
                "INFERENCE_FAILED",
                explanation.fallback_reason
                or "EXPLANATION_FAILED",
            )

        if explanation.explanation is None:
            raise DiagnosisError(
                "Missing explanation payload"
            )

        if (
            explanation.explained_class
            != confidence.predicted_cause
        ):
            raise DiagnosisError(
                "Diagnosis and explanation class mismatch"
            )

        if explanation.model_version != model_version:
            raise DiagnosisError(
                "Explanation model version mismatch"
            )

    except Exception:

        logger.exception(
            "Payment explanation generation failed"
        )

        return fallback(
            "INFERENCE_FAILED",
            "EXPLANATION_FAILED",
        )

    try:

        response = build_diagnosis_response(
            confidence_result=confidence,
            probabilities=probabilities,
            explanation=explanation.explanation,
            model_version=model_version,
            calibration_method=calibration_method,
            start_time=start_time,
        )

        validate_diagnosis_response(response)

        response["latency_ms"] = calculate_latency(
            start_time
        )

        return response

    except Exception:

        logger.exception(
            "Diagnosis response validation failed"
        )

        return fallback(
            "INFERENCE_FAILED",
            "DIAGNOSIS_VALIDATION_FAILED",
        )
