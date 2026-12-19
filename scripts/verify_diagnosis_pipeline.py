
"""Verify diagnosis and SHAP explanation pipeline."""

import json
import math
import sys
from pathlib import Path

import cloudpickle
import numpy as np


ROOT = Path(__file__).resolve().parents[1]

PIPELINE_PATH = (
    ROOT / "artifacts" / "models"
    / "shap_explanation_pipeline.pkl"
)

FIXTURES_PATH = (
    ROOT / "artifacts" / "metadata"
    / "shap_reload_test_inputs.json"
)

CONFIG_PATH = (
    ROOT / "artifacts" / "metadata"
    / "shap_explainability_config.json"
)

CONFIDENCE_PATH = (
    ROOT / "artifacts" / "calibration"
    / "confidence_policy.json"
)

IGNORED_FIELDS = {
    "latency_ms",
    "end_to_end_latency_ms",
}

REL_TOLERANCE = 1e-6
ABS_TOLERANCE = 1e-8

EXPECTED_CLASSES = [
    "AUTH_TIMEOUT",
    "BANK_DOWNTIME",
    "INSUFFICIENT_FUNDS",
    "MERCHANT_ERROR",
    "NETWORK_TRANSIENT",
    "PERMANENT_DECLINE",
    "WRONG_CREDENTIALS",
]


def load_json(path):
    """Load JSON metadata."""

    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def load_pipeline(path):
    """Load trusted diagnosis artifact."""

    with path.open("rb") as file:
        return cloudpickle.load(file)


def normalize(value):
    """Convert NumPy values to Python values."""

    if isinstance(value, np.ndarray):
        return normalize(value.tolist())

    if isinstance(value, np.generic):
        return value.item()

    if isinstance(value, dict):
        return {
            key: normalize(item)
            for key, item in value.items()
            if key not in IGNORED_FIELDS
        }

    if isinstance(value, (list, tuple)):
        return [normalize(item) for item in value]

    return value


def compare_payloads(actual, expected, path="payload"):
    """Compare payloads with numerical tolerance."""

    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return False, f"{path}: expected dictionary"

        if set(actual) != set(expected):
            return False, f"{path}: dictionary keys differ"

        for key in expected:
            matched, reason = compare_payloads(
                actual[key],
                expected[key],
                f"{path}.{key}",
            )

            if not matched:
                return False, reason

        return True, ""

    if isinstance(expected, list):
        if not isinstance(actual, list):
            return False, f"{path}: expected list"

        if len(actual) != len(expected):
            return False, f"{path}: list lengths differ"

        for index, (left, right) in enumerate(
            zip(actual, expected)
        ):
            matched, reason = compare_payloads(
                left,
                right,
                f"{path}[{index}]",
            )

            if not matched:
                return False, reason

        return True, ""

    if isinstance(expected, bool):
        matched = isinstance(actual, bool) and actual == expected

    elif isinstance(expected, (int, float)):
        matched = (
            isinstance(actual, (int, float))
            and not isinstance(actual, bool)
            and math.isclose(
                actual,
                expected,
                rel_tol=REL_TOLERANCE,
                abs_tol=ABS_TOLERANCE,
            )
        )

    else:
        matched = actual == expected

    if not matched:
        return False, (
            f"{path}: actual={actual!r}, "
            f"expected={expected!r}"
        )

    return True, ""


def verify_diagnosis_pipeline():
    """Verify diagnosis and explanation behavior."""

    results = []

    def check(name, condition, detail=""):
        passed = bool(condition)
        results.append((name, passed))

        status = "PASSED" if passed else "FAILED"
        print(f"[{status}] {name}")

        if not passed and detail:
            print(f"         {detail}")

        return passed

    print("\nDIAGNOSIS PIPELINE VERIFICATION")
    print("-" * 65)

    print("\nDEPENDENCY VERIFICATION")
    print("-" * 65)

    for path in [
        PIPELINE_PATH,
        FIXTURES_PATH,
        CONFIG_PATH,
        CONFIDENCE_PATH,
    ]:
        check(f"{path.name} exists", path.is_file())

    if not all(passed for _, passed in results):
        raise RuntimeError("Required dependencies are missing")

    pipeline = load_pipeline(PIPELINE_PATH)
    fixtures = load_json(FIXTURES_PATH)
    config = load_json(CONFIG_PATH)
    policy = load_json(CONFIDENCE_PATH)

    print("\nPIPELINE CONFIGURATION")
    print("-" * 65)

    check("Pipeline loaded", isinstance(pipeline, dict))
    check("Configuration loaded", isinstance(config, dict))
    check("Confidence policy loaded", isinstance(policy, dict))

    check(
        "Model version",
        pipeline["model_version"] == "1.0.0",
    )

    check(
        "Calibration method",
        pipeline["calibration_method"] == "Sigmoid",
    )

    check(
        "Failure class mapping",
        list(pipeline["class_names"]) == EXPECTED_CLASSES,
    )

    check(
        "Raw feature count",
        len(pipeline["raw_features"]) == 14,
    )

    check(
        "Processed feature count",
        len(pipeline["processed_features"]) == 44,
    )

    check(
        "Explanation function callable",
        callable(pipeline["explanation_function"]),
    )

    check(
        "SHAP generation function callable",
        callable(pipeline["shap_generation_function"]),
    )

    check(
        "Saved test fixtures available",
        isinstance(fixtures, list) and len(fixtures) == 10,
    )

    diagnose = pipeline["explanation_function"]

    high_policy = policy["high_confidence"]
    safeguards = policy["uncertainty_safeguards"]

    available_count = 0
    latencies = []

    print("\nRUNTIME AND REPRODUCIBILITY")
    print("-" * 65)

    for index, fixture in enumerate(fixtures, start=1):
        print(f"\nTest record {index}")

        try:
            actual = diagnose(fixture["payment_features"])
            expected = fixture["expected_payload"]

            check(
                "Diagnosis payload returned",
                isinstance(actual, dict),
            )

            matched, reason = compare_payloads(
                normalize(actual),
                normalize(expected),
            )

            check(
                "Saved payload reproducibility",
                matched,
                reason,
            )

            probabilities = actual["probabilities"]

            values = np.asarray(
                list(probabilities.values()),
                dtype=float,
            )

            check(
                "Probability class mapping",
                set(probabilities) == set(EXPECTED_CLASSES),
            )

            check(
                "Probability count",
                values.size == 7,
            )

            check(
                "Finite probabilities",
                np.isfinite(values).all(),
            )

            check(
                "Probability range",
                np.all((values >= 0) & (values <= 1)),
            )

            check(
                "Probability sum",
                np.isclose(values.sum(), 1.0, atol=1e-6),
            )

            predicted_cause = max(
                probabilities,
                key=probabilities.get,
            )

            check(
                "Predicted cause consistency",
                actual["predicted_cause"] == predicted_cause,
            )

            check(
                "Confidence consistency",
                np.isclose(
                    actual["confidence"],
                    values.max(),
                    atol=1e-8,
                ),
            )

            entropy = -np.sum(
                values * np.log(
                    np.clip(values, 1e-15, 1.0)
                )
            ) / np.log(len(EXPECTED_CLASSES))

            sorted_values = np.sort(values)

            margin = (
                sorted_values[-1] - sorted_values[-2]
            )

            check(
                "Normalized entropy consistency",
                np.isclose(
                    actual["normalized_entropy"],
                    entropy,
                    atol=1e-8,
                ),
            )

            check(
                "Probability margin consistency",
                np.isclose(
                    actual["probability_margin"],
                    margin,
                    atol=1e-8,
                ),
            )

            high_confidence = (
                high_policy["enabled"]
                and actual["confidence"]
                >= high_policy["threshold"]
                and actual["normalized_entropy"]
                <= safeguards["maximum_normalized_entropy"]
                and actual["probability_margin"]
                >= safeguards["minimum_probability_margin"]
            )

            expected_level = (
                "HIGH" if high_confidence else "LOW"
            )

            check(
                "Confidence policy consistency",
                actual["confidence_level"] == expected_level,
            )

            check(
                "Automatic payment retry disabled",
                actual["automatic_payment_retry_allowed"]
                is False,
            )

            if actual["confidence_level"] == "HIGH":
                check(
                    "High confidence diagnosis accepted",
                    actual["diagnosis_status"] == "ACCEPTED",
                )

                check(
                    "Recovery policy routing",
                    actual["recovery_policy_allowed"] is True,
                )

                check(
                    "Manual review not required",
                    actual["manual_review_required"] is False,
                )

            else:
                check(
                    "Uncertain recovery blocked",
                    actual["recovery_policy_allowed"] is False,
                )

                check(
                    "Manual review required",
                    actual["manual_review_required"] is True,
                )

            if actual["explanation_status"] == "AVAILABLE":
                available_count += 1

                explanation = actual["explanation"]

                contributions = explanation[
                    "all_feature_contributions"
                ]

                check(
                    "SHAP method",
                    explanation["method"] == "SHAP",
                )

                check(
                    "Explained class consistency",
                    explanation["explained_class"]
                    == actual["predicted_cause"],
                )

                check(
                    "Raw feature contribution count",
                    len(contributions) == 14,
                )

                check(
                    "Raw feature coverage",
                    {
                        item["feature"]
                        for item in contributions
                    } == set(pipeline["raw_features"]),
                )

                shap_values = np.asarray(
                    [
                        item["shap_value"]
                        for item in contributions
                    ],
                    dtype=float,
                )

                check(
                    "Finite SHAP contributions",
                    np.isfinite(shap_values).all(),
                )

                check(
                    "Absolute contribution consistency",
                    all(
                        math.isclose(
                            abs(item["shap_value"]),
                            item["absolute_contribution"],
                            rel_tol=REL_TOLERANCE,
                            abs_tol=ABS_TOLERANCE,
                        )
                        for item in contributions
                    ),
                )

                reconstructed_score = (
                    explanation["baseline_score"]
                    + shap_values.sum()
                )

                original_score = explanation[
                    "original_model_score"
                ]

                check(
                    "Reconstructed score consistency",
                    np.isclose(
                        reconstructed_score,
                        explanation["reconstructed_score"],
                        atol=1e-4,
                        rtol=1e-4,
                    ),
                )

                check(
                    "SHAP additivity",
                    np.isclose(
                        reconstructed_score,
                        original_score,
                        atol=1e-4,
                        rtol=1e-4,
                    ),
                )

                check(
                    "Additivity error consistency",
                    np.isclose(
                        abs(reconstructed_score - original_score),
                        explanation["additivity_error"],
                        atol=1e-4,
                        rtol=1e-4,
                    ),
                )

                top_features = explanation["top_features"]

                check(
                    "Top feature count",
                    len(top_features) == 5,
                )

                top_values = [
                    item["absolute_contribution"]
                    for item in top_features
                ]

                check(
                    "Top feature ranking",
                    top_values == sorted(
                        top_values,
                        reverse=True,
                    ),
                )

                check(
                    "Top feature selection",
                    np.allclose(
                        top_values,
                        sorted(
                            np.abs(shap_values),
                            reverse=True,
                        )[:5],
                        atol=ABS_TOLERANCE,
                        rtol=REL_TOLERANCE,
                    ),
                )

                check(
                    "Explanation summary available",
                    bool(explanation["summary"].strip()),
                )

                check(
                    "Explanation limitation available",
                    bool(explanation["limitation"].strip()),
                )

            latency = float(actual["latency_ms"])

            check(
                "Valid inference latency",
                math.isfinite(latency) and latency >= 0,
            )

            latencies.append(latency)

            print("Predicted cause:", actual["predicted_cause"])
            print("Confidence:", round(actual["confidence"], 6))
            print("Confidence level:", actual["confidence_level"])
            print("Explanation:", actual["explanation_status"])

        except Exception as error:
            check(
                "Runtime execution",
                False,
                f"{type(error).__name__}: {error}",
            )

    check(
        "Available explanations generated",
        available_count > 0,
    )

    print("\nSAFE FALLBACK VERIFICATION")
    print("-" * 65)

    try:
        fallback = diagnose({})

        check(
            "Invalid input fallback returned",
            isinstance(fallback, dict),
        )

        check(
            "Invalid input recovery blocked",
            fallback["recovery_policy_allowed"] is False,
        )

        check(
            "Invalid input automatic retry disabled",
            fallback["automatic_payment_retry_allowed"] is False,
        )

        check(
            "Invalid input manual review required",
            fallback["manual_review_required"] is True,
        )

        check(
            "Invalid input explanation unavailable",
            fallback["explanation_status"] != "AVAILABLE",
        )

    except Exception as error:
        check(
            "Safe fallback execution",
            False,
            f"{type(error).__name__}: {error}",
        )

    print("\nRUNTIME SUMMARY")
    print("-" * 65)

    print("Test fixtures:", len(fixtures))
    print("Available explanations:", available_count)

    if latencies:
        print(
            "Mean latency:",
            f"{np.mean(latencies):.2f} ms",
        )

        print(
            "P95 latency:",
            f"{np.percentile(latencies, 95):.2f} ms",
        )

    passed = sum(status for _, status in results)
    failed = len(results) - passed

    print("\nVERIFICATION SUMMARY")
    print("-" * 65)

    print(f"Total Checks : {len(results)}")
    print(f"Passed       : {passed}")
    print(f"Failed       : {failed}")
    print(f"Status       : {'PASSED' if failed == 0 else 'FAILED'}")

    if failed:
        print("\nFAILED CHECKS")

        for name, status in results:
            if not status:
                print(f"- {name}")

    return failed == 0


if __name__ == "__main__":
    try:
        success = verify_diagnosis_pipeline()
        sys.exit(0 if success else 1)

    except Exception as error:
        print(f"\n[FAILED] {type(error).__name__}: {error}")
        sys.exit(1)
