
"""Generate and validate payment failure explanations."""

from collections.abc import Mapping
from dataclasses import dataclass
from numbers import Integral
from typing import Any

import numpy as np

from app.core import paths

from app.core.config import load_json_config

from app.core.constants import (
    FAILURE_CAUSES,
    RAW_FEATURE_COUNT,
    PROCESSED_FEATURE_COUNT,
    EXPLANATION_AVAILABLE,
    EXPLANATION_UNAVAILABLE,
)

from app.core.exceptions import (
    ExplainabilityError,
    FeatureValidationError,
    ModelCompatibilityError,
)

from app.ml.feature_engineering import (
    RAW_FEATURES,
    validate_payment_features,
)

from app.ml.model_registry import get_model_registry
from app.ml.preprocessor import preprocess_payment

from app.ml.classifier import classify_payment
from app.ml.calibration import calibrate_classification
from app.ml.confidence import evaluate_confidence


DEFAULT_TOP_FEATURES = 5

ADDITIVITY_ATOL = 1e-4
ADDITIVITY_RTOL = 1e-4

NEUTRAL_TOLERANCE = 1e-8


@dataclass(frozen=True, slots=True)
class ExplanationResult:
    """Container for a validated payment explanation."""

    explanation_status: str
    explained_class: str | None
    explanation: dict[str, Any] | None
    fallback_reason: str | None
    model_version: str
    explainability_version: str

    @property
    def is_available(self) -> bool:
        """Return whether an explanation is available."""

        return (
            self.explanation_status
            == EXPLANATION_AVAILABLE
        )


def validate_top_features(
    top_features: int,
) -> int:
    """Validate the requested explanation feature count."""

    if (
        isinstance(top_features, (bool, np.bool_))
        or not isinstance(top_features, Integral)
        or not 1 <= top_features <= RAW_FEATURE_COUNT
    ):
        raise FeatureValidationError(
            "Invalid number of explanation features"
        )

    return int(top_features)


def load_feature_mapping() -> dict:
    """Load the saved SHAP feature mapping."""

    return load_json_config(
        paths.SHAP_FEATURE_MAPPING_PATH
    )


def validate_explainability_contract(
    artifacts,
    mapping: dict,
) -> None:
    """Validate the saved explanation dependencies."""

    pipeline = artifacts.shap_pipeline

    if not isinstance(pipeline, dict):
        raise ModelCompatibilityError(
            "Invalid SHAP pipeline"
        )

    for name in (
        "explanation_function",
        "shap_generation_function",
    ):

        if not callable(pipeline.get(name)):
            raise ModelCompatibilityError(
                f"Missing SHAP function: {name}"
            )

    if tuple(pipeline["class_names"]) != FAILURE_CAUSES:
        raise ModelCompatibilityError(
            "SHAP class order mismatch"
        )

    if tuple(mapping["raw_features"]) != tuple(RAW_FEATURES):
        raise ModelCompatibilityError(
            "SHAP raw feature order mismatch"
        )

    if mapping["raw_feature_count"] != RAW_FEATURE_COUNT:
        raise ModelCompatibilityError(
            "SHAP raw feature count mismatch"
        )

    if (
        mapping["processed_feature_count"]
        != PROCESSED_FEATURE_COUNT
    ):
        raise ModelCompatibilityError(
            "SHAP processed feature count mismatch"
        )

    processed_features = tuple(
        artifacts.preprocessor.get_feature_names_out()
    )

    if (
        tuple(mapping["processed_features"])
        != processed_features
    ):
        raise ModelCompatibilityError(
            "SHAP processed feature order mismatch"
        )

    if (
        tuple(pipeline["processed_features"])
        != processed_features
    ):
        raise ModelCompatibilityError(
            "SHAP pipeline feature order mismatch"
        )

    if tuple(pipeline["raw_features"]) != tuple(RAW_FEATURES):
        raise ModelCompatibilityError(
            "SHAP pipeline raw feature mismatch"
        )

    feature_mapping = mapping[
        "processed_to_raw_feature"
    ]

    if set(feature_mapping) != set(processed_features):
        raise ModelCompatibilityError(
            "Incomplete SHAP processed feature mapping"
        )

    if set(feature_mapping.values()) != set(RAW_FEATURES):
        raise ModelCompatibilityError(
            "Incomplete SHAP raw feature mapping"
        )

    if set(mapping["feature_display_names"]) != set(RAW_FEATURES):
        raise ModelCompatibilityError(
            "Incomplete SHAP display names"
        )

    if mapping["aggregation_method"] != "SIGNED_SUM":
        raise ModelCompatibilityError(
            "Unexpected SHAP aggregation method"
        )

    if mapping["aggregation_preserves_additivity"] is not True:
        raise ModelCompatibilityError(
            "SHAP aggregation must preserve additivity"
        )

    if (
        mapping["output_space"] != "Raw Class Margin"
        or pipeline["output_space"] != "Raw Class Margin"
    ):
        raise ModelCompatibilityError(
            "Unexpected SHAP output space"
        )

    if (
        mapping["model_version"]
        != artifacts.config.model_version
    ):
        raise ModelCompatibilityError(
            "SHAP model version mismatch"
        )

    if tuple(mapping["class_names"]) != FAILURE_CAUSES:
        raise ModelCompatibilityError(
            "SHAP mapping class order mismatch"
        )

    if (
        artifacts.shap_config[
            "automatic_payment_retry_allowed"
        ] is not False
    ):
        raise ModelCompatibilityError(
            "Automatic payment retry must remain disabled"
        )


def validate_numeric_value(
    value,
    name: str,
) -> float:
    """Validate a finite numerical explanation value."""

    if (
        isinstance(value, (bool, np.bool_))
        or not isinstance(
            value,
            (int, float, np.integer, np.floating),
        )
    ):
        raise ExplainabilityError(
            f"Invalid numerical value: {name}"
        )

    value = float(value)

    if not np.isfinite(value):
        raise ExplainabilityError(
            f"Non-finite explanation value: {name}"
        )

    return value


def validate_contributions(
    contributions: list,
    payment_features: Mapping,
    mapping: dict,
) -> None:
    """Validate all aggregated feature contributions."""

    if (
        not isinstance(contributions, list)
        or len(contributions) != RAW_FEATURE_COUNT
    ):
        raise ExplainabilityError(
            "Invalid raw feature contribution count"
        )

    seen = set()
    magnitudes = []

    required_fields = {
        "feature",
        "display_name",
        "feature_value",
        "shap_value",
        "absolute_contribution",
        "direction",
        "description",
    }

    for item in contributions:

        if (
            not isinstance(item, dict)
            or not required_fields.issubset(item)
        ):
            raise ExplainabilityError(
                "Invalid feature contribution structure"
            )

        feature = item["feature"]

        if feature not in RAW_FEATURES or feature in seen:
            raise ExplainabilityError(
                f"Invalid contribution feature: {feature}"
            )

        seen.add(feature)

        expected_name = mapping[
            "feature_display_names"
        ][feature]

        if item["display_name"] != expected_name:
            raise ExplainabilityError(
                f"Invalid display name: {feature}"
            )

        expected_value = payment_features[feature]

        if isinstance(expected_value, (bool, np.bool_)):

            value_matches = (
                isinstance(
                    item["feature_value"],
                    (bool, np.bool_),
                )
                and item["feature_value"] == expected_value
            )

        else:

            value_matches = (
                item["feature_value"] == expected_value
            )

        if not value_matches:
            raise ExplainabilityError(
                f"Feature value mismatch: {feature}"
            )

        contribution = validate_numeric_value(
            item["shap_value"],
            feature,
        )

        magnitude = validate_numeric_value(
            item["absolute_contribution"],
            feature,
        )

        if not np.isclose(
            magnitude,
            abs(contribution),
            rtol=1e-9,
            atol=1e-12,
        ):
            raise ExplainabilityError(
                f"Contribution magnitude mismatch: {feature}"
            )

        if contribution > NEUTRAL_TOLERANCE:
            direction = "SUPPORTS"

        elif contribution < -NEUTRAL_TOLERANCE:
            direction = "OPPOSES"

        else:
            direction = "NEUTRAL"

        if item["direction"] != direction:
            raise ExplainabilityError(
                f"Contribution direction mismatch: {feature}"
            )

        if (
            not isinstance(item["description"], str)
            or not item["description"].strip()
        ):
            raise ExplainabilityError(
                f"Missing feature description: {feature}"
            )

        magnitudes.append(magnitude)

    if seen != set(RAW_FEATURES):
        raise ExplainabilityError(
            "Incomplete raw feature contributions"
        )

    if any(
        left < right
        for left, right in zip(
            magnitudes,
            magnitudes[1:],
        )
    ):
        raise ExplainabilityError(
            "Feature contributions are not ranked correctly"
        )


def validate_explanation(
    explanation: dict,
    payment_features: Mapping,
    predicted_cause: str,
    original_model_score: float,
    top_features: int,
    mapping: dict,
) -> None:
    """Validate explanation structure and SHAP additivity."""

    if not isinstance(explanation, dict):
        raise ExplainabilityError(
            "Invalid explanation payload"
        )

    required_fields = {
        "method",
        "explained_class",
        "output_space",
        "baseline_score",
        "original_model_score",
        "reconstructed_score",
        "additivity_error",
        "top_features",
        "supporting_features",
        "opposing_features",
        "all_feature_contributions",
        "summary",
        "limitation",
    }

    if not required_fields.issubset(explanation):
        raise ExplainabilityError(
            "Incomplete explanation payload"
        )

    if explanation["method"] != "SHAP":
        raise ExplainabilityError(
            "Unexpected explanation method"
        )

    if explanation["explained_class"] != predicted_cause:
        raise ExplainabilityError(
            "Explained class does not match calibrated class"
        )

    if explanation["output_space"] != "Raw Class Margin":
        raise ExplainabilityError(
            "Unexpected explanation output space"
        )

    contributions = explanation[
        "all_feature_contributions"
    ]

    validate_contributions(
        contributions,
        payment_features,
        mapping,
    )

    baseline = validate_numeric_value(
        explanation["baseline_score"],
        "baseline_score",
    )

    model_score = validate_numeric_value(
        explanation["original_model_score"],
        "original_model_score",
    )

    reconstructed = validate_numeric_value(
        explanation["reconstructed_score"],
        "reconstructed_score",
    )

    additivity_error = validate_numeric_value(
        explanation["additivity_error"],
        "additivity_error",
    )

    if not np.isclose(
        model_score,
        original_model_score,
        rtol=1e-6,
        atol=1e-8,
    ):
        raise ExplainabilityError(
            "Explanation model score mismatch"
        )

    calculated_score = baseline + sum(
        float(item["shap_value"])
        for item in contributions
    )

    if not np.isclose(
        reconstructed,
        calculated_score,
        rtol=1e-9,
        atol=1e-8,
    ):
        raise ExplainabilityError(
            "SHAP reconstruction mismatch"
        )

    calculated_error = abs(
        reconstructed - model_score
    )

    if not np.isclose(
        additivity_error,
        calculated_error,
        rtol=1e-6,
        atol=1e-10,
    ):
        raise ExplainabilityError(
            "SHAP additivity error mismatch"
        )

    if not np.isclose(
        reconstructed,
        model_score,
        rtol=ADDITIVITY_RTOL,
        atol=ADDITIVITY_ATOL,
    ):
        raise ExplainabilityError(
            "SHAP additivity verification failed"
        )

    if explanation["top_features"] != contributions[:top_features]:
        raise ExplainabilityError(
            "Incorrect top feature ranking"
        )

    for field, direction in (
        ("supporting_features", "SUPPORTS"),
        ("opposing_features", "OPPOSES"),
    ):

        expected = [
            item
            for item in contributions
            if item["direction"] == direction
        ][:top_features]

        if explanation[field] != expected:
            raise ExplainabilityError(
                f"Incorrect explanation ranking: {field}"
            )

    for field in ("summary", "limitation"):

        if (
            not isinstance(explanation[field], str)
            or not explanation[field].strip()
        ):
            raise ExplainabilityError(
                f"Missing explanation text: {field}"
            )


def create_explanation_fallback(
    reason: str,
    model_version: str,
    explainability_version: str,
) -> ExplanationResult:
    """Return an unavailable explanation."""

    return ExplanationResult(
        explanation_status=EXPLANATION_UNAVAILABLE,
        explained_class=None,
        explanation=None,
        fallback_reason=reason,
        model_version=model_version,
        explainability_version=explainability_version,
    )


def explain_payment(
    payment_features: Mapping,
    top_features: int = DEFAULT_TOP_FEATURES,
) -> ExplanationResult:
    """Generate a validated explanation for one payment."""

    artifacts = get_model_registry().get_artifacts()

    mapping = load_feature_mapping()

    validate_explainability_contract(
        artifacts,
        mapping,
    )

    model_version = artifacts.config.model_version

    explainability_version = mapping[
        "explainability_version"
    ]

    try:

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

        return create_explanation_fallback(
            reason="INVALID_OR_UNSUPPORTED_INPUT",
            model_version=model_version,
            explainability_version=explainability_version,
        )

    try:

        classification = classify_payment(validated)

        calibrated = calibrate_classification(
            classification
        )

        decision = evaluate_confidence(
            calibrated
        )[0]

        if decision.predicted_cause is None:

            return create_explanation_fallback(
                reason=(
                    decision.fallback_reason
                    or "INVALID_OR_UNSUPPORTED_INPUT"
                ),
                model_version=model_version,
                explainability_version=explainability_version,
            )

        predicted_cause = decision.predicted_cause

        class_id = FAILURE_CAUSES.index(
            predicted_cause
        )

        margins = np.asarray(
            artifacts.model.predict(
                processed.features.to_numpy(),
                output_margin=True,
            )
        )

        if (
            margins.shape != (1, len(FAILURE_CAUSES))
            or not np.isfinite(margins).all()
        ):
            raise ExplainabilityError(
                "Invalid original model margins"
            )

        original_score = float(
            margins[0, class_id]
        )

        original_function = artifacts.shap_pipeline[
            "explanation_function"
        ]

        payload = original_function(
            validated,
            top_features=top_features,
        )

        if (
            payload.get("explanation_status")
            != EXPLANATION_AVAILABLE
        ):

            return create_explanation_fallback(
                reason=(
                    payload.get("fallback_reason")
                    or "EXPLANATION_FAILED"
                ),
                model_version=model_version,
                explainability_version=explainability_version,
            )

        if payload.get("predicted_cause") != predicted_cause:
            raise ExplainabilityError(
                "Original and application predictions differ"
            )

        if not np.isclose(
            payload["confidence"],
            decision.confidence,
            rtol=1e-6,
            atol=1e-8,
        ):
            raise ExplainabilityError(
                "Explanation confidence mismatch"
            )

        explanation = payload["explanation"]

        validate_explanation(
            explanation=explanation,
            payment_features=validated,
            predicted_cause=predicted_cause,
            original_model_score=original_score,
            top_features=top_features,
            mapping=mapping,
        )

        return ExplanationResult(
            explanation_status=EXPLANATION_AVAILABLE,
            explained_class=predicted_cause,
            explanation=explanation,
            fallback_reason=None,
            model_version=model_version,
            explainability_version=explainability_version,
        )

    except Exception:

        return create_explanation_fallback(
            reason="EXPLANATION_FAILED",
            model_version=model_version,
            explainability_version=explainability_version,
        )
