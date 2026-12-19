"""Verify classification behavior and prediction consistency."""

import math

from copy import deepcopy

import numpy as np
import pytest

from app.core.constants import FAILURE_CAUSES

from app.ml.diagnosis_pipeline import diagnose_payment


@pytest.fixture
def diagnosis_result(payment_features):
    return diagnose_payment(payment_features)


@pytest.mark.integration
def test_valid_classification(diagnosis_result):
    assert diagnosis_result["predicted_cause"] in FAILURE_CAUSES

    assert (
        diagnosis_result["original_predicted_cause"]
        in FAILURE_CAUSES
    )


@pytest.mark.integration
def test_probability_classes(diagnosis_result):
    probabilities = diagnosis_result["probabilities"]

    assert len(probabilities) == 7
    assert set(probabilities) == set(FAILURE_CAUSES)


@pytest.mark.integration
def test_probability_range(diagnosis_result):
    for probability in diagnosis_result["probabilities"].values():
        assert math.isfinite(probability)
        assert 0 <= probability <= 1


@pytest.mark.integration
def test_probability_sum(diagnosis_result):
    probabilities = diagnosis_result["probabilities"]

    assert sum(probabilities.values()) == pytest.approx(
        1.0,
        abs=1e-6,
    )


@pytest.mark.integration
def test_predicted_class_matches_probability(
    diagnosis_result,
):
    probabilities = diagnosis_result["probabilities"]

    expected = max(
        probabilities,
        key=probabilities.get,
    )

    assert diagnosis_result["predicted_cause"] == expected


@pytest.mark.integration
def test_prediction_confidence(diagnosis_result):
    expected = max(
        diagnosis_result["probabilities"].values()
    )

    assert diagnosis_result["confidence"] == pytest.approx(
        expected,
        abs=1e-8,
    )


@pytest.mark.regression
def test_reference_prediction(diagnosis_result):
    assert diagnosis_result["predicted_cause"] == "AUTH_TIMEOUT"

    assert diagnosis_result["confidence"] == pytest.approx(
        0.9992964605355804,
        abs=1e-6,
    )


@pytest.mark.regression
def test_prediction_reproducibility(payment_features):
    first = diagnose_payment(payment_features)
    second = diagnose_payment(payment_features)

    first.pop("latency_ms", None)
    second.pop("latency_ms", None)

    assert first == second


@pytest.mark.integration
def test_input_not_modified(payment_features):
    original = deepcopy(payment_features)

    diagnose_payment(payment_features)

    assert payment_features == original


@pytest.mark.integration
@pytest.mark.parametrize(
    "method",
    ["upi", "card", "netbanking", "wallet"],
)
def test_supported_payment_methods(
    payment_features,
    method,
):
    payment_features["payment_method"] = method

    result = diagnose_payment(payment_features)

    assert result["predicted_cause"] in FAILURE_CAUSES
    assert len(result["probabilities"]) == 7


@pytest.mark.integration
@pytest.mark.parametrize(
    "field",
    [
        "error_source",
        "error_step",
        "error_reason",
        "payment_method",
        "amount_bucket",
        "hour_of_day",
        "day_of_week",
        "bank_success_rate_1h",
        "bank_failure_count_1h",
        "method_success_rate_1h",
        "customer_success_rate_30d",
        "customer_failure_count_7d",
        "is_month_end",
        "is_maintenance_window",
    ],
)
def test_missing_feature_fallback(
    payment_features,
    field,
):
    payment_features.pop(field)

    result = diagnose_payment(payment_features)

    assert result["manual_review_required"] is True
    assert result["recovery_policy_allowed"] is False
    assert result["automatic_payment_retry_allowed"] is False


@pytest.mark.integration
@pytest.mark.parametrize(
    "field,value",
    [
        ("hour_of_day", -1),
        ("hour_of_day", 24),
        ("day_of_week", -1),
        ("day_of_week", 7),
        ("bank_success_rate_1h", -0.1),
        ("bank_success_rate_1h", 1.1),
        ("customer_success_rate_30d", -0.1),
        ("customer_success_rate_30d", 1.1),
        ("bank_failure_count_1h", -1),
        ("customer_failure_count_7d", -1),
        ("hour_of_day", np.nan),
        ("bank_success_rate_1h", np.inf),
    ],
)
def test_invalid_feature_fallback(
    payment_features,
    field,
    value,
):
    payment_features[field] = value

    result = diagnose_payment(payment_features)

    assert result["manual_review_required"] is True
    assert result["recovery_policy_allowed"] is False
    assert result["automatic_payment_retry_allowed"] is False


@pytest.mark.integration
def test_inference_latency(diagnosis_result):
    latency = diagnosis_result["latency_ms"]

    assert math.isfinite(latency)
    assert latency >= 0


@pytest.mark.safety
def test_automatic_retry_disabled(diagnosis_result):
    assert (
        diagnosis_result["automatic_payment_retry_allowed"]
        is False
    )