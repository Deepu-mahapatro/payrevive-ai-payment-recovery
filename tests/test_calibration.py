"""Verify calibrated probabilities and confidence calculations."""

import json
import math

import numpy as np
import pytest

from app.core.constants import FAILURE_CAUSES

from app.core.paths import (
    CALIBRATION_CONFIG_PATH,
    CONFIDENCE_POLICY_PATH,
)

from app.ml.diagnosis_pipeline import diagnose_payment


@pytest.fixture
def calibrated_result(payment_features):
    return diagnose_payment(payment_features)


@pytest.mark.unit
def test_calibration_configuration():
    configuration = json.loads(
        CALIBRATION_CONFIG_PATH.read_text(
            encoding="utf-8"
        )
    )

    assert isinstance(configuration, dict)
    assert configuration


@pytest.mark.unit
def test_confidence_configuration():
    configuration = json.loads(
        CONFIDENCE_POLICY_PATH.read_text(
            encoding="utf-8"
        )
    )

    assert isinstance(configuration, dict)
    assert configuration


@pytest.mark.integration
def test_calibration_method(calibrated_result):
    method = calibrated_result["calibration_method"]

    assert isinstance(method, str)
    assert "sigmoid" in method.lower()


@pytest.mark.integration
def test_calibrated_probability_count(calibrated_result):
    assert len(calibrated_result["probabilities"]) == 7


@pytest.mark.integration
def test_calibrated_class_mapping(calibrated_result):
    assert set(
        calibrated_result["probabilities"]
    ) == set(FAILURE_CAUSES)


@pytest.mark.integration
def test_calibrated_probabilities_finite(calibrated_result):
    values = np.array(
        list(calibrated_result["probabilities"].values()),
        dtype=float,
    )

    assert np.isfinite(values).all()


@pytest.mark.integration
def test_calibrated_probability_bounds(calibrated_result):
    values = np.array(
        list(calibrated_result["probabilities"].values()),
        dtype=float,
    )

    assert np.all(values >= 0)
    assert np.all(values <= 1)


@pytest.mark.integration
def test_calibrated_probability_normalization(
    calibrated_result,
):
    values = list(
        calibrated_result["probabilities"].values()
    )

    assert sum(values) == pytest.approx(
        1.0,
        abs=1e-6,
    )


@pytest.mark.integration
def test_normalized_entropy(calibrated_result):
    probabilities = np.array(
        list(calibrated_result["probabilities"].values()),
        dtype=float,
    )

    positive = probabilities[probabilities > 0]

    expected = float(
        -np.sum(positive * np.log(positive))
        / np.log(len(probabilities))
    )

    actual = calibrated_result["normalized_entropy"]

    assert math.isfinite(actual)
    assert 0 <= actual <= 1

    assert actual == pytest.approx(
        expected,
        abs=1e-6,
    )


@pytest.mark.integration
def test_probability_margin(calibrated_result):
    probabilities = sorted(
        calibrated_result["probabilities"].values(),
        reverse=True,
    )

    expected = probabilities[0] - probabilities[1]

    actual = calibrated_result["probability_margin"]

    assert 0 <= actual <= 1

    assert actual == pytest.approx(
        expected,
        abs=1e-8,
    )


@pytest.mark.integration
def test_prediction_change_flag(calibrated_result):
    expected = (
        calibrated_result["predicted_cause"]
        != calibrated_result["original_predicted_cause"]
    )

    assert (
        calibrated_result["prediction_changed_by_calibration"]
        == expected
    )


@pytest.mark.regression
def test_reference_calibrated_confidence(calibrated_result):
    assert calibrated_result["confidence"] == pytest.approx(
        0.9992964605355804,
        abs=1e-6,
    )


@pytest.mark.regression
def test_reference_entropy(calibrated_result):
    assert (
        calibrated_result["normalized_entropy"]
        == pytest.approx(
            0.0034151821225533716,
            abs=1e-6,
        )
    )


@pytest.mark.regression
def test_reference_margin(calibrated_result):
    assert (
        calibrated_result["probability_margin"]
        == pytest.approx(
            0.9988988077040633,
            abs=1e-6,
        )
    )


@pytest.mark.regression
def test_calibration_reproducibility(payment_features):
    first = diagnose_payment(payment_features)
    second = diagnose_payment(payment_features)

    assert first["probabilities"] == second["probabilities"]
    assert first["confidence"] == second["confidence"]

    assert (
        first["normalized_entropy"]
        == second["normalized_entropy"]
    )

    assert (
        first["probability_margin"]
        == second["probability_margin"]
    )


@pytest.mark.safety
def test_calibration_failure_fallback(payment_features):
    payment_features["bank_success_rate_1h"] = float("nan")

    result = diagnose_payment(payment_features)

    assert result["manual_review_required"] is True
    assert result["recovery_policy_allowed"] is False
    assert result["automatic_payment_retry_allowed"] is False


@pytest.mark.integration
def test_high_confidence_reference(calibrated_result):
    assert calibrated_result["confidence_level"] == "HIGH"
    assert calibrated_result["diagnosis_status"] == "ACCEPTED"
    assert calibrated_result["confidence"] >= 0.80
    assert calibrated_result["normalized_entropy"] <= 0.50
    assert calibrated_result["probability_margin"] >= 0.20