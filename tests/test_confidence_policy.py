
"""Verify diagnosis confidence and safety routing."""

import math

from copy import deepcopy

import numpy as np
import pytest

from app.ml.diagnosis_pipeline import diagnose_payment


HIGH_CONFIDENCE_THRESHOLD = 0.80
MAX_NORMALIZED_ENTROPY = 0.50
MIN_PROBABILITY_MARGIN = 0.20


@pytest.fixture
def diagnosis_result(payment_features):
    return diagnose_payment(payment_features)


@pytest.mark.integration
def test_confidence_level(diagnosis_result):

    assert diagnosis_result["confidence_level"] in (
        "HIGH",
        "MEDIUM",
        "LOW",
    )


@pytest.mark.regression
def test_reference_high_confidence(diagnosis_result):

    assert diagnosis_result["confidence_level"] == "HIGH"

    assert diagnosis_result["confidence"] >= (
        HIGH_CONFIDENCE_THRESHOLD
    )


@pytest.mark.integration
def test_confidence_threshold(diagnosis_result):

    if diagnosis_result["confidence_level"] == "HIGH":

        assert diagnosis_result["confidence"] >= (
            HIGH_CONFIDENCE_THRESHOLD
        )


@pytest.mark.integration
def test_entropy_threshold(diagnosis_result):

    if diagnosis_result["confidence_level"] == "HIGH":

        assert diagnosis_result["normalized_entropy"] <= (
            MAX_NORMALIZED_ENTROPY
        )


@pytest.mark.integration
def test_margin_threshold(diagnosis_result):

    if diagnosis_result["confidence_level"] == "HIGH":

        assert diagnosis_result["probability_margin"] >= (
            MIN_PROBABILITY_MARGIN
        )


@pytest.mark.integration
def test_confidence_is_finite(diagnosis_result):

    assert math.isfinite(
        diagnosis_result["confidence"]
    )


@pytest.mark.integration
def test_confidence_range(diagnosis_result):

    assert 0 <= diagnosis_result["confidence"] <= 1


@pytest.mark.integration
def test_entropy_range(diagnosis_result):

    assert 0 <= diagnosis_result["normalized_entropy"] <= 1


@pytest.mark.integration
def test_probability_margin_range(diagnosis_result):

    assert 0 <= diagnosis_result["probability_margin"] <= 1


@pytest.mark.regression
def test_medium_confidence_disabled(diagnosis_result):

    assert diagnosis_result["confidence_level"] != "MEDIUM"


@pytest.mark.integration
def test_high_confidence_acceptance(diagnosis_result):

    assert diagnosis_result["diagnosis_status"] == "ACCEPTED"

    assert diagnosis_result["recovery_policy_allowed"] is True

    assert diagnosis_result["manual_review_required"] is False


@pytest.mark.safety
def test_automatic_retry_disabled(diagnosis_result):

    assert (
        diagnosis_result["automatic_payment_retry_allowed"]
        is False
    )


@pytest.mark.safety
@pytest.mark.parametrize(
    "field,value",
    [
        ("hour_of_day", -1),
        ("hour_of_day", 24),
        ("day_of_week", -1),
        ("day_of_week", 7),
        ("bank_success_rate_1h", -0.01),
        ("bank_success_rate_1h", 1.01),
        ("method_success_rate_1h", -0.01),
        ("method_success_rate_1h", 1.01),
        ("customer_success_rate_30d", -0.01),
        ("customer_success_rate_30d", 1.01),
        ("bank_failure_count_1h", -1),
        ("customer_failure_count_7d", -1),
        ("hour_of_day", np.nan),
        ("bank_success_rate_1h", np.inf),
        ("customer_success_rate_30d", -np.inf),
    ],
)
def test_invalid_input_confidence_fallback(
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

    assert result["fallback_reason"]


@pytest.mark.safety
@pytest.mark.parametrize(
    "field",
    [
        "payment_method",
        "error_source",
        "error_step",
        "error_reason",
        "hour_of_day",
        "day_of_week",
        "amount_bucket",
        "bank_success_rate_1h",
        "customer_success_rate_30d",
        "is_month_end",
        "is_maintenance_window",
    ],
)
def test_missing_input_confidence_fallback(
    payment_features,
    field,
):

    payment_features.pop(field)

    result = diagnose_payment(payment_features)

    assert result["confidence_level"] == "LOW"

    assert result["manual_review_required"] is True

    assert result["recovery_policy_allowed"] is False

    assert result["automatic_payment_retry_allowed"] is False


@pytest.mark.safety
def test_empty_input_fallback():

    result = diagnose_payment({})

    assert result["confidence_level"] == "LOW"

    assert result["manual_review_required"] is True

    assert result["recovery_policy_allowed"] is False

    assert result["automatic_payment_retry_allowed"] is False


@pytest.mark.integration
@pytest.mark.parametrize(
    "method",
    [
        "upi",
        "card",
        "netbanking",
        "wallet",
    ],
)
def test_confidence_routing_consistency(
    payment_features,
    method,
):

    payment_features["payment_method"] = method

    result = diagnose_payment(payment_features)

    assert result["confidence_level"] in (
        "HIGH",
        "LOW",
    )

    assert result["automatic_payment_retry_allowed"] is False

    if result["confidence_level"] == "HIGH":

        assert result["confidence"] >= HIGH_CONFIDENCE_THRESHOLD

        assert (
            result["normalized_entropy"]
            <= MAX_NORMALIZED_ENTROPY
        )

        assert (
            result["probability_margin"]
            >= MIN_PROBABILITY_MARGIN
        )

    else:

        assert result["manual_review_required"] is True

        assert result["recovery_policy_allowed"] is False


@pytest.mark.regression
def test_confidence_reproducibility(payment_features):

    first = diagnose_payment(payment_features)

    second = diagnose_payment(payment_features)

    fields = (
        "confidence",
        "confidence_level",
        "normalized_entropy",
        "probability_margin",
        "diagnosis_status",
        "recovery_policy_allowed",
        "manual_review_required",
    )

    for field in fields:

        assert first[field] == second[field]


@pytest.mark.integration
def test_input_integrity(payment_features):

    original = deepcopy(payment_features)

    diagnose_payment(payment_features)

    assert payment_features == original
