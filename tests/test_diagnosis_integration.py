
"""Verify complete payment diagnosis integration."""

import json
import math

from copy import deepcopy

import pytest

from app.core.constants import FAILURE_CAUSES
from app.ml.diagnosis_pipeline import diagnose_payment


EXPECTED_FIELDS = {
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


@pytest.fixture
def diagnosis(payment_features):
    return diagnose_payment(payment_features)


@pytest.mark.integration
def test_diagnosis_schema(diagnosis):
    assert set(diagnosis) == EXPECTED_FIELDS


@pytest.mark.integration
def test_diagnosis_prediction(diagnosis):
    assert diagnosis["predicted_cause"] in FAILURE_CAUSES
    assert diagnosis["confidence_level"] == "HIGH"
    assert diagnosis["diagnosis_status"] == "ACCEPTED"


@pytest.mark.integration
def test_probability_distribution(diagnosis):
    probabilities = diagnosis["probabilities"]

    assert set(probabilities) == set(FAILURE_CAUSES)

    assert all(
        math.isfinite(value) and 0 <= value <= 1
        for value in probabilities.values()
    )

    assert sum(probabilities.values()) == pytest.approx(
        1.0, abs=1e-6
    )

    assert diagnosis["predicted_cause"] == max(
        probabilities,
        key=probabilities.get,
    )


@pytest.mark.integration
def test_explanation_consistency(diagnosis):
    assert diagnosis["explanation_status"] == "AVAILABLE"

    explanation = diagnosis["explanation"]

    assert (
        explanation["explained_class"]
        == diagnosis["predicted_cause"]
    )

    assert abs(explanation["additivity_error"]) <= 1e-4

    assert len(
        explanation["all_feature_contributions"]
    ) == 14


@pytest.mark.integration
def test_json_serialization(diagnosis):
    serialized = json.dumps(
        diagnosis,
        allow_nan=False,
    )

    assert json.loads(serialized) == diagnosis


@pytest.mark.regression
def test_reference_diagnosis(diagnosis):
    assert diagnosis["predicted_cause"] == "AUTH_TIMEOUT"

    assert diagnosis["confidence"] == pytest.approx(
        0.9992964605355804,
        abs=1e-6,
    )


@pytest.mark.integration
def test_pipeline_reproducibility(payment_features):
    first = diagnose_payment(payment_features)
    second = diagnose_payment(payment_features)

    first.pop("latency_ms")
    second.pop("latency_ms")

    assert first == second


@pytest.mark.integration
def test_input_integrity(payment_features):
    original = deepcopy(payment_features)

    diagnose_payment(payment_features)

    assert payment_features == original


@pytest.mark.safety
@pytest.mark.parametrize(
    "field,value",
    [
        ("hour_of_day", -1),
        ("hour_of_day", 24),
        ("day_of_week", 7),
        ("bank_success_rate_1h", -0.1),
        ("customer_success_rate_30d", 1.1),
        ("bank_failure_count_1h", -1),
    ],
)
def test_pipeline_safe_fallback(
    payment_features,
    field,
    value,
):
    payment_features[field] = value

    result = diagnose_payment(payment_features)

    assert result["confidence_level"] == "LOW"
    assert result["manual_review_required"] is True
    assert result["recovery_policy_allowed"] is False
    assert result["automatic_payment_retry_allowed"] is False
    assert result["explanation_status"] == "UNAVAILABLE"


@pytest.mark.safety
def test_automatic_retry_disabled(diagnosis):
    assert diagnosis["automatic_payment_retry_allowed"] is False


@pytest.mark.integration
def test_diagnosis_latency(diagnosis):
    assert math.isfinite(diagnosis["latency_ms"])
    assert diagnosis["latency_ms"] >= 0
