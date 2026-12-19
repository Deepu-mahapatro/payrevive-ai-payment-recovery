
"""Verify SHAP explanations and mathematical consistency."""

import json
import math

from copy import deepcopy

import pytest

from app.core.paths import (
    SHAP_PIPELINE_PATH,
    SHAP_CONFIG_PATH,
    SHAP_FEATURE_MAPPING_PATH,
    SHAP_MANIFEST_PATH,
)

from app.core.constants import FAILURE_CAUSES

from app.ml.diagnosis_pipeline import diagnose_payment


EXPECTED_EXPLANATION_FIELDS = {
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


@pytest.fixture
def diagnosis_result(payment_features):

    return diagnose_payment(payment_features)


@pytest.fixture
def explanation(diagnosis_result):

    assert diagnosis_result["explanation_status"] == "AVAILABLE"

    assert isinstance(
        diagnosis_result["explanation"],
        dict,
    )

    return diagnosis_result["explanation"]


@pytest.mark.unit
@pytest.mark.parametrize(
    "path",
    [
        SHAP_PIPELINE_PATH,
        SHAP_CONFIG_PATH,
        SHAP_FEATURE_MAPPING_PATH,
        SHAP_MANIFEST_PATH,
    ],
)
def test_shap_artifact_exists(path):

    assert path.is_file()

    assert path.stat().st_size > 0


@pytest.mark.unit
@pytest.mark.parametrize(
    "path",
    [
        SHAP_CONFIG_PATH,
        SHAP_FEATURE_MAPPING_PATH,
        SHAP_MANIFEST_PATH,
    ],
)
def test_shap_configuration(path):

    configuration = json.loads(
        path.read_text(encoding="utf-8")
    )

    assert isinstance(configuration, dict)

    assert configuration


@pytest.mark.integration
def test_explanation_available(diagnosis_result):

    assert diagnosis_result["explanation_status"] == "AVAILABLE"

    assert diagnosis_result["explanation"] is not None


@pytest.mark.regression
def test_explanation_schema(explanation):

    assert set(explanation) == EXPECTED_EXPLANATION_FIELDS


@pytest.mark.integration
def test_explanation_method(explanation):

    assert isinstance(explanation["method"], str)

    assert "shap" in explanation["method"].lower()


@pytest.mark.integration
def test_explained_class(
    explanation,
    diagnosis_result,
):

    assert explanation["explained_class"] in FAILURE_CAUSES

    assert (
        explanation["explained_class"]
        == diagnosis_result["predicted_cause"]
    )


@pytest.mark.integration
def test_output_space(explanation):

    assert isinstance(
        explanation["output_space"],
        str,
    )

    assert explanation["output_space"].strip()


@pytest.mark.integration
@pytest.mark.parametrize(
    "field",
    [
        "baseline_score",
        "original_model_score",
        "reconstructed_score",
        "additivity_error",
    ],
)
def test_explanation_numeric_values(
    explanation,
    field,
):

    assert math.isfinite(explanation[field])


@pytest.mark.integration
def test_shap_additivity(explanation):

    assert abs(
        explanation["additivity_error"]
    ) <= 1e-4


@pytest.mark.integration
def test_model_score_reconstruction(explanation):

    assert explanation["reconstructed_score"] == pytest.approx(
        explanation["original_model_score"],
        abs=1e-4,
    )


@pytest.mark.integration
def test_additivity_error_consistency(explanation):

    expected_error = abs(
        explanation["original_model_score"]
        - explanation["reconstructed_score"]
    )

    assert abs(
        explanation["additivity_error"]
    ) == pytest.approx(
        expected_error,
        abs=1e-6,
    )


@pytest.mark.integration
def test_all_feature_contributions(explanation):

    contributions = explanation[
        "all_feature_contributions"
    ]

    assert isinstance(
        contributions,
        (list, dict),
    )

    assert len(contributions) == 14


@pytest.mark.integration
def test_default_top_features(explanation):

    assert len(explanation["top_features"]) == 5


@pytest.mark.integration
@pytest.mark.parametrize(
    "top_features",
    range(1, 15),
)
def test_custom_top_feature_count(
    payment_features,
    top_features,
):

    result = diagnose_payment(
        payment_features,
        top_features=top_features,
    )

    assert result["explanation_status"] == "AVAILABLE"

    explanation = result["explanation"]

    assert len(
        explanation["top_features"]
    ) == top_features

    assert len(
        explanation["all_feature_contributions"]
    ) == 14

    assert abs(
        explanation["additivity_error"]
    ) <= 1e-4


@pytest.mark.integration
def test_supporting_features(explanation):

    assert isinstance(
        explanation["supporting_features"],
        list,
    )

    assert len(
        explanation["supporting_features"]
    ) <= 14


@pytest.mark.integration
def test_opposing_features(explanation):

    assert isinstance(
        explanation["opposing_features"],
        list,
    )

    assert len(
        explanation["opposing_features"]
    ) <= 14


@pytest.mark.integration
def test_explanation_summary(explanation):

    assert isinstance(explanation["summary"], str)

    assert explanation["summary"].strip()


@pytest.mark.integration
def test_explanation_limitation(explanation):

    assert isinstance(explanation["limitation"], str)

    assert explanation["limitation"].strip()


@pytest.mark.integration
def test_explanation_json_serialization(explanation):

    serialized = json.dumps(
        explanation,
        allow_nan=False,
    )

    restored = json.loads(serialized)

    assert restored == explanation


@pytest.mark.regression
def test_explanation_reproducibility(payment_features):

    first = diagnose_payment(payment_features)

    second = diagnose_payment(payment_features)

    assert first["explanation_status"] == "AVAILABLE"

    assert second["explanation_status"] == "AVAILABLE"

    assert first["explanation"] == second["explanation"]


@pytest.mark.integration
def test_explanation_input_integrity(payment_features):

    original = deepcopy(payment_features)

    diagnose_payment(payment_features)

    assert payment_features == original


@pytest.mark.safety
def test_invalid_input_explanation_fallback(
    payment_features,
):

    payment_features["hour_of_day"] = -1

    result = diagnose_payment(payment_features)

    assert result["explanation_status"] == "UNAVAILABLE"

    assert result["explanation"] is None

    assert result["manual_review_required"] is True

    assert result["recovery_policy_allowed"] is False

    assert result["automatic_payment_retry_allowed"] is False


@pytest.mark.safety
def test_missing_input_explanation_fallback(
    payment_features,
):

    payment_features.pop("payment_method")

    result = diagnose_payment(payment_features)

    assert result["explanation_status"] == "UNAVAILABLE"

    assert result["explanation"] is None

    assert result["manual_review_required"] is True

    assert result["recovery_policy_allowed"] is False


@pytest.mark.safety
def test_explanation_safety_flags(diagnosis_result):

    assert (
        diagnosis_result["automatic_payment_retry_allowed"]
        is False
    )

    if diagnosis_result["explanation_status"] != "AVAILABLE":

        assert diagnosis_result["manual_review_required"] is True

        assert diagnosis_result["recovery_policy_allowed"] is False


@pytest.mark.integration
def test_explanation_latency(diagnosis_result):

    assert math.isfinite(
        diagnosis_result["latency_ms"]
    )

    assert diagnosis_result["latency_ms"] >= 0
