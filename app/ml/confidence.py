
"""Evaluate calibrated confidence and safe diagnosis routing."""

from dataclasses import dataclass
from numbers import Real

import numpy as np

from app.core.constants import (
    FAILURE_CAUSES,
    NUMBER_OF_CLASSES,
    CONFIDENCE_HIGH,
    CONFIDENCE_MEDIUM,
    CONFIDENCE_LOW,
    DIAGNOSIS_INVALID_INPUT,
    DIAGNOSIS_INFERENCE_FAILED,
)

from app.core.exceptions import (
    ConfidenceEvaluationError,
    CalibrationError,
    ModelCompatibilityError,
)

from app.ml.model_registry import get_model_registry

from app.ml.calibration import (
    CalibrationResult,
    validate_calibration_probabilities,
)


@dataclass(frozen=True, slots=True)
class ConfidenceResult:
    """Container for confidence and routing decisions."""

    predicted_cause: str | None
    original_predicted_cause: str | None
    prediction_changed_by_calibration: bool | None
    confidence: float | None
    normalized_entropy: float | None
    probability_margin: float | None
    confidence_level: str
    diagnosis_status: str
    fallback_reason: str | None
    next_step: str
    recovery_policy_allowed: bool
    automatic_payment_retry_allowed: bool
    manual_review_required: bool
    confidence_policy_version: str


def validate_unit_value(
    name: str,
    value: Real,
) -> float:
    """Validate a numerical value between zero and one."""

    if (
        isinstance(value, (bool, np.bool_))
        or not isinstance(value, Real)
    ):
        raise ConfidenceEvaluationError(
            f"Invalid numerical value: {name}"
        )

    value = float(value)

    if not np.isfinite(value) or not 0 <= value <= 1:
        raise ConfidenceEvaluationError(
            f"Out-of-range value: {name}"
        )

    return value


def validate_confidence_policy(policy: dict) -> None:
    """Validate the saved confidence policy contract."""

    if not isinstance(policy, dict):
        raise ModelCompatibilityError(
            "Invalid confidence policy"
        )

    try:
        high = policy["high_confidence"]
        medium = policy["medium_confidence"]
        safeguards = policy["uncertainty_safeguards"]
        routing = policy["routing_policy"]

        if high["enabled"] is not True:
            raise ModelCompatibilityError(
                "HIGH confidence must be enabled"
            )

        if (
            medium["enabled"] is not False
            or medium["threshold"] is not None
        ):
            raise ModelCompatibilityError(
                "Unexpected MEDIUM confidence configuration"
            )

        validate_unit_value(
            "HIGH threshold",
            high["threshold"],
        )

        validate_unit_value(
            "Maximum normalized entropy",
            safeguards["maximum_normalized_entropy"],
        )

        validate_unit_value(
            "Minimum probability margin",
            safeguards["minimum_probability_margin"],
        )

        if safeguards["applied_to"] != CONFIDENCE_HIGH:
            raise ModelCompatibilityError(
                "Unexpected uncertainty safeguard policy"
            )

        if policy["automatic_payment_retry_allowed"] is not False:
            raise ModelCompatibilityError(
                "Automatic payment retry must remain disabled"
            )

        if policy["deployment_status"] != "NOT_APPROVED":
            raise ModelCompatibilityError(
                "Unexpected deployment approval status"
            )

        expected_routes = {
            CONFIDENCE_HIGH: {
                "diagnosis_status": "ACCEPTED",
                "next_step": "RECOVERY_POLICY_EVALUATION",
                "recovery_policy_allowed": True,
                "automatic_payment_retry_allowed": False,
                "manual_review_required": False,
            },
            CONFIDENCE_MEDIUM: {
                "diagnosis_status": "REQUIRES_VERIFICATION",
                "next_step": "ADDITIONAL_VERIFICATION",
                "recovery_policy_allowed": False,
                "automatic_payment_retry_allowed": False,
                "manual_review_required": True,
            },
            CONFIDENCE_LOW: {
                "diagnosis_status": "UNCERTAIN",
                "next_step": "MANUAL_REVIEW",
                "recovery_policy_allowed": False,
                "automatic_payment_retry_allowed": False,
                "manual_review_required": True,
            },
        }

        for level, expected in expected_routes.items():

            if routing[level] != expected:
                raise ModelCompatibilityError(
                    f"Invalid confidence route: {level}"
                )

        fallback_statuses = {
            "invalid_input_fallback": "INVALID_INPUT",
            "inference_failure_fallback": "INFERENCE_FAILED",
        }

        for name, status in fallback_statuses.items():

            expected = {
                "diagnosis_status": status,
                "next_step": "MANUAL_REVIEW",
                "recovery_policy_allowed": False,
                "automatic_payment_retry_allowed": False,
                "manual_review_required": True,
            }

            if policy[name] != expected:
                raise ModelCompatibilityError(
                    f"Invalid fallback policy: {name}"
                )

    except (KeyError, TypeError, ConfidenceEvaluationError) as error:
        raise ModelCompatibilityError(
            "Confidence policy validation failed"
        ) from error


def get_confidence_policy() -> dict:
    """Retrieve and validate the saved confidence policy."""

    artifacts = get_model_registry().get_artifacts()

    policy = artifacts.confidence_policy

    validate_confidence_policy(policy)

    expected = {
        "policy_version": (
            artifacts.config.confidence_policy_version
        ),
        "model_version": artifacts.config.model_version,
        "calibration_version": (
            artifacts.config.calibration_version
        ),
        "calibration_method": (
            artifacts.config.calibration_method
        ),
    }

    for name, value in expected.items():

        if policy.get(name) != value:
            raise ModelCompatibilityError(
                f"Confidence policy version mismatch: {name}"
            )

    return policy


def validate_confidence_probabilities(
    probabilities: np.ndarray,
) -> None:
    """Validate probabilities for uncertainty evaluation."""

    if (
        not isinstance(probabilities, np.ndarray)
        or probabilities.ndim != 2
    ):
        raise ConfidenceEvaluationError(
            "Expected a two-dimensional probability array"
        )

    try:
        validate_calibration_probabilities(
            probabilities,
            probabilities.shape[0],
        )

    except CalibrationError as error:
        raise ConfidenceEvaluationError(
            str(error)
        ) from error


def calculate_normalized_entropy(
    probabilities: np.ndarray,
) -> np.ndarray:
    """Calculate normalized multiclass prediction entropy."""

    validate_confidence_probabilities(probabilities)

    values = probabilities.astype(
        np.float64,
        copy=False,
    )

    entropy = -np.sum(
        values
        * np.log(
            np.clip(values, 1e-15, 1.0)
        ),
        axis=1,
    ) / np.log(NUMBER_OF_CLASSES)

    return np.clip(entropy, 0.0, 1.0)


def calculate_probability_margin(
    probabilities: np.ndarray,
) -> np.ndarray:
    """Calculate the difference between the top probabilities."""

    validate_confidence_probabilities(probabilities)

    ordered = np.sort(
        probabilities,
        axis=1,
    )

    return ordered[:, -1] - ordered[:, -2]


def classify_confidence_level(
    confidence: float,
    normalized_entropy: float,
    probability_margin: float,
    policy: dict | None = None,
) -> str:
    """Assign confidence using the saved policy thresholds."""

    confidence = validate_unit_value(
        "Confidence",
        confidence,
    )

    normalized_entropy = validate_unit_value(
        "Normalized entropy",
        normalized_entropy,
    )

    probability_margin = validate_unit_value(
        "Probability margin",
        probability_margin,
    )

    if policy is None:
        policy = get_confidence_policy()
    else:
        validate_confidence_policy(policy)

    high = policy["high_confidence"]
    safeguards = policy["uncertainty_safeguards"]

    if (
        confidence >= high["threshold"]
        and normalized_entropy
        <= safeguards["maximum_normalized_entropy"]
        and probability_margin
        >= safeguards["minimum_probability_margin"]
    ):
        return CONFIDENCE_HIGH

    return CONFIDENCE_LOW


def create_confidence_fallback(
    diagnosis_status: str,
    reason: str,
    policy: dict | None = None,
) -> ConfidenceResult:
    """Create a safe manual review decision."""

    if policy is None:
        policy = get_confidence_policy()
    else:
        validate_confidence_policy(policy)

    fallback_keys = {
        DIAGNOSIS_INVALID_INPUT: (
            "invalid_input_fallback"
        ),
        DIAGNOSIS_INFERENCE_FAILED: (
            "inference_failure_fallback"
        ),
    }

    if diagnosis_status not in fallback_keys:
        raise ConfidenceEvaluationError(
            "Unsupported fallback diagnosis status"
        )

    route = policy[
        fallback_keys[diagnosis_status]
    ]

    return ConfidenceResult(
        predicted_cause=None,
        original_predicted_cause=None,
        prediction_changed_by_calibration=None,
        confidence=None,
        normalized_entropy=None,
        probability_margin=None,
        confidence_level=CONFIDENCE_LOW,
        fallback_reason=reason,
        confidence_policy_version=(
            policy["policy_version"]
        ),
        **route,
    )


def evaluate_confidence(
    result: CalibrationResult,
) -> tuple[ConfidenceResult, ...]:
    """Evaluate calibrated predictions and routing decisions."""

    if not isinstance(result, CalibrationResult):
        raise ConfidenceEvaluationError(
            "Expected a CalibrationResult object"
        )

    policy = get_confidence_policy()

    versions = (
        result.model_version,
        result.calibration_version,
        result.calibration_method,
    )

    expected_versions = (
        policy["model_version"],
        policy["calibration_version"],
        policy["calibration_method"],
    )

    if versions != expected_versions:
        raise ModelCompatibilityError(
            "Calibrated prediction version mismatch"
        )

    if tuple(
        result.probabilities.columns
    ) != FAILURE_CAUSES:
        raise ConfidenceEvaluationError(
            "Calibrated class order mismatch"
        )

    probabilities = result.probabilities.to_numpy()

    validate_confidence_probabilities(probabilities)

    count = len(probabilities)

    class_ids = probabilities.argmax(axis=1)

    expected_causes = tuple(
        FAILURE_CAUSES[index]
        for index in class_ids
    )

    if (
        not np.array_equal(
            result.predicted_class_ids,
            class_ids,
        )
        or result.predicted_causes != expected_causes
    ):
        raise ConfidenceEvaluationError(
            "Calibrated predicted cause mismatch"
        )

    if (
        result.confidences.shape != (count,)
        or not np.allclose(
            result.confidences,
            probabilities.max(axis=1),
            rtol=0,
            atol=1e-8,
        )
    ):
        raise ConfidenceEvaluationError(
            "Calibrated confidence mismatch"
        )

    flags = result.unknown_category_flags
    details = result.unknown_categories

    if (
        not isinstance(flags, np.ndarray)
        or flags.dtype != np.bool_
        or flags.shape != (count,)
        or not isinstance(details, tuple)
        or len(details) != count
        or not all(
            isinstance(record, dict)
            for record in details
        )
    ):
        raise ConfidenceEvaluationError(
            "Invalid unknown category information"
        )

    if not np.array_equal(
        flags,
        np.asarray(
            [bool(record) for record in details],
            dtype=bool,
        ),
    ):
        raise ConfidenceEvaluationError(
            "Unknown category information mismatch"
        )

    if (
        len(result.original_predicted_causes) != count
        or any(
            cause not in FAILURE_CAUSES
            for cause in result.original_predicted_causes
        )
    ):
        raise ConfidenceEvaluationError(
            "Invalid original prediction information"
        )

    changed = result.prediction_changed_by_calibration

    expected_changed = np.asarray(
        [
            original != calibrated
            for original, calibrated in zip(
                result.original_predicted_causes,
                result.predicted_causes,
            )
        ],
        dtype=bool,
    )

    if (
        not isinstance(changed, np.ndarray)
        or changed.dtype != np.bool_
        or not np.array_equal(
            changed,
            expected_changed,
        )
    ):
        raise ConfidenceEvaluationError(
            "Invalid calibration change information"
        )

    entropies = calculate_normalized_entropy(
        probabilities
    )

    margins = calculate_probability_margin(
        probabilities
    )

    decisions = []

    for position in range(count):

        if flags[position]:

            decisions.append(
                create_confidence_fallback(
                    diagnosis_status=DIAGNOSIS_INVALID_INPUT,
                    reason="INVALID_OR_UNSUPPORTED_INPUT",
                    policy=policy,
                )
            )

            continue

        confidence = float(
            result.confidences[position]
        )

        entropy = float(entropies[position])
        margin = float(margins[position])

        level = classify_confidence_level(
            confidence,
            entropy,
            margin,
            policy,
        )

        route = policy["routing_policy"][level]

        decisions.append(
            ConfidenceResult(
                predicted_cause=(
                    result.predicted_causes[position]
                ),
                original_predicted_cause=(
                    result.original_predicted_causes[position]
                ),
                prediction_changed_by_calibration=bool(
                    changed[position]
                ),
                confidence=confidence,
                normalized_entropy=entropy,
                probability_margin=margin,
                confidence_level=level,
                fallback_reason=None,
                confidence_policy_version=(
                    policy["policy_version"]
                ),
                **route,
            )
        )

    return tuple(decisions)
