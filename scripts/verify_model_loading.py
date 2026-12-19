"""Verify local preprocessor and label encoder."""

from pathlib import Path
from xgboost import XGBClassifier

import joblib
import numpy as np
import pandas as pd
import json
import hashlib
import cloudpickle


from sklearn.utils.validation import check_is_fitted
from sklearn.exceptions import NotFittedError


# Project paths
ROOT = Path(__file__).resolve().parents[1]

PREPROCESSOR_PATH = (
    ROOT / "artifacts/preprocessors/preprocessor.joblib"
)

LABEL_ENCODER_PATH = (
    ROOT / "artifacts/preprocessors/label_encoder.joblib"
)
MODEL_PATH = (
    ROOT / "artifacts/models/selected_model.json"
)

VALIDATION_DATA_PATH = (
    ROOT / "data/processed/X_validation.csv"
)
CALIBRATOR_PATH = (
    ROOT / "artifacts/calibration/selected_calibrator.pkl"
)

CALIBRATION_CONFIG_PATH = (
    ROOT / "artifacts/calibration/calibration_config.json"
)

CONFIDENCE_POLICY_PATH = (
    ROOT / "artifacts/calibration/confidence_policy.json"
)

# Expected model configuration
EXPECTED_FEATURE_COUNT = 44

EXPECTED_CLASSES = [
    "AUTH_TIMEOUT",
    "BANK_DOWNTIME",
    "INSUFFICIENT_FUNDS",
    "MERCHANT_ERROR",
    "NETWORK_TRANSIENT",
    "PERMANENT_DECLINE",
    "WRONG_CREDENTIALS"
]


def verify_preprocessing():
    """Verify saved preprocessing components."""

    results = []

    def check(name, condition):
        passed = bool(condition)
        results.append((name, passed))

        status = "PASSED" if passed else "FAILED"

        print(f"{name:<70} {status}")

    print("=" * 90)
    print("PREPROCESSOR AND LABEL ENCODER VERIFICATION")
    print("=" * 90)

    # Verify artifact files
    check(
        "Preprocessor file exists",
        PREPROCESSOR_PATH.is_file()
    )

    check(
        "Label encoder file exists",
        LABEL_ENCODER_PATH.is_file()
    )

    # Load saved artifacts
    preprocessor = joblib.load(PREPROCESSOR_PATH)
    label_encoder = joblib.load(LABEL_ENCODER_PATH)

    check(
        "Preprocessor loaded successfully",
        preprocessor is not None
    )

    check(
        "Label encoder loaded successfully",
        label_encoder is not None
    )

    # Verify transform method
    check(
        "Preprocessor transform method available",
        callable(getattr(preprocessor, "transform", None))
    )

    # Verify fitted preprocessor
    try:
        check_is_fitted(preprocessor)
        preprocessor_fitted = True

    except NotFittedError:
        preprocessor_fitted = False

    check(
        "Preprocessor fitted successfully",
        preprocessor_fitted
    )

    # Verify processed features
    feature_names = preprocessor.get_feature_names_out()

    check(
        "Processed feature count equals 44",
        len(feature_names) == EXPECTED_FEATURE_COUNT
    )

    check(
        "Processed feature names are unique",
        len(set(feature_names)) == len(feature_names)
    )

    # Verify fitted label encoder
    check(
        "Label encoder fitted successfully",
        hasattr(label_encoder, "classes_")
    )

    classes = label_encoder.classes_.tolist()

    check(
        "Failure cause count equals 7",
        len(classes) == len(EXPECTED_CLASSES)
    )

    check(
        "Failure cause class order matches",
        classes == EXPECTED_CLASSES
    )

    # Verify label encoding
    encoded = label_encoder.transform(EXPECTED_CLASSES)

    check(
        "Label encoding matches expected indices",
        np.array_equal(encoded, np.arange(7))
    )

    # Verify label decoding
    decoded = label_encoder.inverse_transform(encoded)

    check(
        "Label decoding matches original classes",
        decoded.tolist() == EXPECTED_CLASSES
    )

    # Display preprocessor information
    print("\n" + "=" * 90)
    print("PREPROCESSOR INFORMATION")
    print("=" * 90)

    print(f"Type: {type(preprocessor).__name__}")
    print(f"Input features: {preprocessor.n_features_in_}")
    print(f"Output features: {len(feature_names)}")

    print("\nPROCESSED FEATURE NAMES")
    print("-" * 90)

    for index, name in enumerate(feature_names, start=1):
        print(f"{index:02d}. {name}")

    # Display label mapping
    print("\n" + "=" * 90)
    print("FAILURE CAUSE LABEL MAPPING")
    print("=" * 90)

    for index, label in enumerate(classes):
        print(f"{index} -> {label}")

    # Verification summary
    total = len(results)
    passed = sum(status for _, status in results)
    failed = total - passed

    print("\n" + "=" * 90)
    print("PREPROCESSING VERIFICATION SUMMARY")
    print("=" * 90)

    print(f"Total checks: {total}")
    print(f"Passed checks: {passed}")
    print(f"Failed checks: {failed}")

    if failed:

        print("\nFAILED CHECKS")

        for name, status in results:
            if not status:
                print(f" - {name}")

        raise RuntimeError(
            "Preprocessing verification failed"
        )

    print("PREPROCESSING STATUS: COMPLETED")
    print("=" * 90)

    return preprocessor, label_encoder


def verify_model(preprocessor, label_encoder):
    """Verify trained model loading and prediction."""

    results = []

    def check(name, condition):
        passed = bool(condition)
        results.append((name, passed))

        status = "PASSED" if passed else "FAILED"

        print(f"{name:<70} {status}")

    print("\n" + "=" * 90)
    print("TRAINED MODEL VERIFICATION")
    print("=" * 90)

    # Verify required files
    check(
        "Model file exists",
        MODEL_PATH.is_file()
    )

    check(
        "Validation dataset exists",
        VALIDATION_DATA_PATH.is_file()
    )

    # Load native XGBoost model
    model = XGBClassifier()
    model.load_model(str(MODEL_PATH))

    check(
        "Model loaded successfully",
        model is not None
    )

    check(
        "Model fitted successfully",
        hasattr(model, "classes_")
        and hasattr(model, "n_features_in_")
    )

    check(
        "Model predict method available",
        callable(getattr(model, "predict", None))
    )

    check(
        "Model probability method available",
        callable(getattr(model, "predict_proba", None))
    )

    # Verify model configuration
    check(
        "Model input feature count equals 44",
        model.n_features_in_ == EXPECTED_FEATURE_COUNT
    )

    check(
        "Model class count equals 7",
        len(model.classes_) == len(EXPECTED_CLASSES)
    )

    check(
        "Model class order matches label encoder",
        np.array_equal(
            model.classes_,
            np.arange(len(EXPECTED_CLASSES))
        )
    )

    # Load validation dataset
    X_validation = pd.read_csv(VALIDATION_DATA_PATH)

    check(
        "Validation dataset loaded successfully",
        not X_validation.empty
    )

    check(
        "Validation feature count equals 44",
        X_validation.shape[1] == EXPECTED_FEATURE_COUNT
    )

    expected_features = (
        preprocessor.get_feature_names_out().tolist()
    )

    feature_order_valid = (
        X_validation.columns.tolist() == expected_features
    )

    check(
        "Validation feature names and order match",
        feature_order_valid
    )

    model_features = model.get_booster().feature_names

    check(
        "Model feature names match preprocessor",
        model_features is None
        or list(model_features) == expected_features
    )

    check(
        "Validation dataset contains finite values",
        np.isfinite(
            X_validation.to_numpy(dtype=float)
        ).all()
    )

    check(
        "Validation dataset contains at least 10 records",
        len(X_validation) >= 10
    )

    # Stop before inference if compatibility checks fail
    if not all(status for _, status in results):
        raise RuntimeError(
            "Model or validation compatibility check failed"
        )

    # Select validation records
    X_sample = X_validation.head(10).copy()

    # Execute model inference
    predictions = np.asarray(
        model.predict(X_sample)
    )

    probabilities = np.asarray(
        model.predict_proba(X_sample)
    )

    # Verify prediction outputs
    check(
        "Prediction count equals sample count",
        predictions.shape == (len(X_sample),)
    )

    check(
        "Predicted labels are valid",
        np.isin(predictions, model.classes_).all()
    )

    check(
        "Probability output shape is correct",
        probabilities.shape == (
            len(X_sample),
            len(EXPECTED_CLASSES)
        )
    )

    check(
        "Predicted probabilities are finite",
        np.isfinite(probabilities).all()
    )

    check(
        "Predicted probabilities are within valid range",
        np.all(
            (probabilities >= 0)
            & (probabilities <= 1)
        )
    )

    check(
        "Probability rows sum to one",
        np.allclose(
            probabilities.sum(axis=1),
            1.0,
            atol=1e-6,
            rtol=0
        )
    )

    check(
        "Predictions match highest probability classes",
        np.array_equal(
            predictions,
            model.classes_[
                np.argmax(probabilities, axis=1)
            ]
        )
    )

    # Decode predicted labels
    predicted_causes = label_encoder.inverse_transform(
        predictions.astype(int)
    )

    check(
        "Predicted failure causes decoded successfully",
        np.isin(
            predicted_causes,
            EXPECTED_CLASSES
        ).all()
    )

    # Display model information
    print("\n" + "=" * 90)
    print("MODEL INFORMATION")
    print("=" * 90)

    print(f"Model type: {type(model).__name__}")
    print(f"Input features: {model.n_features_in_}")
    print(f"Output classes: {len(model.classes_)}")
    print(f"Validation records: {len(X_validation)}")
    print(f"Validation shape: {X_validation.shape}")
    print(f"Prediction shape: {predictions.shape}")
    print(f"Probability shape: {probabilities.shape}")

    # Display prediction results
    prediction_results = pd.DataFrame({
        "Record": np.arange(1, len(X_sample) + 1),
        "Predicted_Label": predictions,
        "Predicted_Cause": predicted_causes,
        "Model_Probability": probabilities.max(axis=1)
    })

    print("\n" + "=" * 90)
    print("SAMPLE PREDICTION RESULTS")
    print("=" * 90)

    print(
        prediction_results.to_string(
            index=False,
            float_format=lambda value: f"{value:.6f}"
        )
    )

    # Display class probabilities
    probability_results = pd.DataFrame(
        probabilities,
        columns=label_encoder.classes_
    )

    print("\n" + "=" * 90)
    print("CLASS PROBABILITIES")
    print("=" * 90)

    print(
        probability_results.to_string(
            index=False,
            float_format=lambda value: f"{value:.6f}"
        )
    )

    # Verification summary
    total = len(results)
    passed = sum(status for _, status in results)
    failed = total - passed

    print("\n" + "=" * 90)
    print("MODEL VERIFICATION SUMMARY")
    print("=" * 90)

    print(f"Total checks: {total}")
    print(f"Passed checks: {passed}")
    print(f"Failed checks: {failed}")

    if failed:

        print("\nFAILED CHECKS")

        for name, status in results:

            if not status:
                print(f" - {name}")

        raise RuntimeError(
            "Model verification failed"
        )

    print("MODEL STATUS: VERIFIED")
    print("VERIFICATION STATUS: COMPLETED")
    print("=" * 90)

    return model


def verify_calibration(model, label_encoder):
    """Verify saved calibration and confidence policy."""

    results = []

    def check(name, condition):
        passed = bool(condition)
        results.append((name, passed))

        status = "PASSED" if passed else "FAILED"

        print(f"{name:<75} {status}")

    def require_passed():
        if not all(status for _, status in results):
            raise RuntimeError(
                "Calibration verification failed"
            )

    def checksum(path):
        return hashlib.sha256(
            path.read_bytes()
        ).hexdigest()

    print("\n" + "=" * 90)
    print("CALIBRATION AND CONFIDENCE VERIFICATION")
    print("=" * 90)

    # Verify required files
    check(
        "Calibrator file exists",
        CALIBRATOR_PATH.is_file()
    )

    check(
        "Calibration configuration exists",
        CALIBRATION_CONFIG_PATH.is_file()
    )

    check(
        "Confidence policy exists",
        CONFIDENCE_POLICY_PATH.is_file()
    )

    require_passed()

    # Load saved configurations
    calibration_config = json.loads(
        CALIBRATION_CONFIG_PATH.read_text(
            encoding="utf-8"
        )
    )

    confidence_policy = json.loads(
        CONFIDENCE_POLICY_PATH.read_text(
            encoding="utf-8"
        )
    )

    check(
        "Calibration configuration loaded",
        isinstance(calibration_config, dict)
    )

    check(
        "Confidence policy loaded",
        isinstance(confidence_policy, dict)
    )

    # Verify artifact checksums
    check(
        "Calibrator checksum matches configuration",
        checksum(CALIBRATOR_PATH)
        == calibration_config["calibrator_sha256"]
    )

    check(
        "Preprocessor checksum matches configuration",
        checksum(PREPROCESSOR_PATH)
        == calibration_config["preprocessor_sha256"]
    )

    check(
        "Label encoder checksum matches configuration",
        checksum(LABEL_ENCODER_PATH)
        == calibration_config["label_encoder_sha256"]
    )

    original_model_path = (
        ROOT / "artifacts/models/selected_model.joblib"
    )

    check(
        "Original model checksum matches configuration",
        checksum(original_model_path)
        == calibration_config["model_sha256"]
    )

    require_passed()

    # Load saved calibrator
    with CALIBRATOR_PATH.open("rb") as file:
        calibrator = cloudpickle.load(file)

    check(
        "Calibrator loaded successfully",
        calibrator is not None
    )

    check(
        "Calibrator is callable",
        callable(calibrator)
    )

    # Verify calibration configuration
    check(
        "Calibration method is Sigmoid",
        calibration_config["selected_method"] == "Sigmoid"
    )

    check(
        "Saved function uses configured calibration method",
        getattr(calibrator, "__globals__", {}).get(
            "SELECTED_CALIBRATION_METHOD"
        ) == calibration_config["selected_method"]
    )

    check(
        "Calibration class count equals seven",
        calibration_config["number_of_classes"] == 7
    )

    check(
        "Calibration class names match label encoder",
        calibration_config["class_names"]
        == label_encoder.classes_.tolist()
    )

    check(
        "Calibration class indices match model",
        calibration_config["class_ids"]
        == model.classes_.tolist()
    )

    check(
        "Calibration input type is valid",
        calibration_config["input_type"]
        == "multiclass_probabilities"
    )

    check(
        "Calibration output type is valid",
        calibration_config["output_type"]
        == "multiclass_probabilities"
    )

    check(
        "Model versions match",
        calibration_config["model_version"]
        == confidence_policy["model_version"]
    )

    check(
        "Calibration versions match",
        calibration_config["calibration_version"]
        == confidence_policy["calibration_version"]
    )

    check(
        "Calibration methods match",
        calibration_config["selected_method"]
        == confidence_policy["calibration_method"]
    )

    require_passed()

    # Load processed validation records
    X_validation = pd.read_csv(
        VALIDATION_DATA_PATH
    )

    check(
        "Validation contains at least 100 records",
        len(X_validation) >= 100
    )

    require_passed()

    X_sample = X_validation.head(100).copy()

    # Generate original probabilities
    original_probabilities = np.asarray(
        model.predict_proba(X_sample),
        dtype=float
    )

    expected_shape = (
        len(X_sample),
        len(label_encoder.classes_)
    )

    check(
        "Original probability shape is correct",
        original_probabilities.shape == expected_shape
    )

    check(
        "Original probabilities are finite",
        np.isfinite(original_probabilities).all()
    )

    check(
        "Original probabilities are within valid range",
        np.all(
            (original_probabilities >= 0)
            & (original_probabilities <= 1)
        )
    )

    check(
        "Original probability rows sum to one",
        np.allclose(
            original_probabilities.sum(axis=1),
            1.0,
            atol=1e-6,
            rtol=0
        )
    )

    require_passed()

    # Apply saved calibration function
    calibrated_probabilities = np.asarray(
        calibrator(original_probabilities.copy()),
        dtype=float
    )

    check(
        "Calibrated probability shape is correct",
        calibrated_probabilities.shape == expected_shape
    )

    check(
        "Calibrated probabilities are finite",
        np.isfinite(calibrated_probabilities).all()
    )

    check(
        "Calibrated probabilities are within valid range",
        np.all(
            (calibrated_probabilities >= 0)
            & (calibrated_probabilities <= 1)
        )
    )

    check(
        "Calibrated probability rows sum to one",
        np.allclose(
            calibrated_probabilities.sum(axis=1),
            1.0,
            atol=1e-6,
            rtol=0
        )
    )

    require_passed()

    # Verify calibration reproducibility
    repeated_probabilities = np.asarray(
        calibrator(original_probabilities.copy()),
        dtype=float
    )

    check(
        "Calibration produces reproducible results",
        np.allclose(
            calibrated_probabilities,
            repeated_probabilities,
            atol=1e-10,
            rtol=0
        )
    )

    # Load confidence thresholds
    high_policy = confidence_policy["high_confidence"]
    medium_policy = confidence_policy["medium_confidence"]

    safeguards = confidence_policy[
        "uncertainty_safeguards"
    ]

    routing_policy = confidence_policy["routing_policy"]

    high_threshold = high_policy["threshold"]

    maximum_entropy = safeguards[
        "maximum_normalized_entropy"
    ]

    minimum_margin = safeguards[
        "minimum_probability_margin"
    ]

    check(
        "HIGH confidence is enabled",
        high_policy["enabled"] is True
    )

    check(
        "HIGH confidence threshold is preserved",
        high_threshold == 0.8
    )

    check(
        "MEDIUM confidence is disabled",
        medium_policy["enabled"] is False
    )

    check(
        "MEDIUM confidence threshold is undefined",
        medium_policy["threshold"] is None
    )

    check(
        "Maximum normalized entropy is preserved",
        maximum_entropy == 0.5
    )

    check(
        "Minimum probability margin is preserved",
        minimum_margin == 0.2
    )

    check(
        "Uncertainty safeguards apply to HIGH",
        safeguards["applied_to"] == "HIGH"
    )

    check(
        "Confidence policy remains a candidate policy",
        confidence_policy["policy_status"]
        == "CANDIDATE_POLICY"
    )

    require_passed()

    # Calculate confidence metrics
    def calculate_metrics(probabilities):

        confidence = np.max(
            probabilities,
            axis=1
        )

        sorted_probabilities = np.sort(
            probabilities,
            axis=1
        )

        margin = (
            sorted_probabilities[:, -1]
            - sorted_probabilities[:, -2]
        )

        safe_probabilities = np.clip(
            probabilities,
            1e-15,
            1.0
        )

        entropy = -np.sum(
            probabilities * np.log(safe_probabilities),
            axis=1
        ) / np.log(probabilities.shape[1])

        return confidence, entropy, margin

    confidence, entropy, margin = calculate_metrics(
        calibrated_probabilities
    )

    check(
        "Confidence values are valid",
        np.isfinite(confidence).all()
        and np.all(
            (confidence >= 0)
            & (confidence <= 1)
        )
    )

    check(
        "Normalized entropy values are valid",
        np.isfinite(entropy).all()
        and np.all(
            (entropy >= -1e-10)
            & (entropy <= 1.0 + 1e-6)
        )
    )

    check(
        "Probability margin values are valid",
        np.isfinite(margin).all()
        and np.all(
            (margin >= 0)
            & (margin <= 1)
        )
    )

    # Evaluate confidence levels
    def evaluate_confidence(
        confidence_values,
        entropy_values,
        margin_values
    ):

        high_mask = (
            high_policy["enabled"]
            & (confidence_values >= high_threshold)
            & (entropy_values <= maximum_entropy)
            & (margin_values >= minimum_margin)
        )

        return np.where(
            high_mask,
            "HIGH",
            "LOW"
        )

    confidence_levels = evaluate_confidence(
        confidence,
        entropy,
        margin
    )

    check(
        "Confidence levels are valid",
        np.isin(
            confidence_levels,
            ["HIGH", "LOW"]
        ).all()
    )

    check(
        "No MEDIUM confidence predictions generated",
        not np.any(
            confidence_levels == "MEDIUM"
        )
    )

    # Verify HIGH confidence safeguards
    high_mask = confidence_levels == "HIGH"

    check(
        "HIGH predictions meet confidence threshold",
        np.all(
            confidence[high_mask] >= high_threshold
        )
    )

    check(
        "HIGH predictions meet entropy safeguard",
        np.all(
            entropy[high_mask] <= maximum_entropy
        )
    )

    check(
        "HIGH predictions meet margin safeguard",
        np.all(
            margin[high_mask] >= minimum_margin
        )
    )

    # Verify confidence boundary conditions
    test_confidence = np.array([
        0.90,
        0.80,
        0.79,
        0.90,
        0.90
    ])

    test_entropy = np.array([
        0.20,
        0.50,
        0.20,
        0.51,
        0.20
    ])

    test_margin = np.array([
        0.60,
        0.20,
        0.60,
        0.60,
        0.19
    ])

    expected_levels = np.array([
        "HIGH",
        "HIGH",
        "LOW",
        "LOW",
        "LOW"
    ])

    actual_levels = evaluate_confidence(
        test_confidence,
        test_entropy,
        test_margin
    )

    check(
        "Confidence boundary tests passed",
        np.array_equal(
            actual_levels,
            expected_levels
        )
    )

    # Verify saved routing configuration
    expected_routes = {
        "HIGH": {
            "diagnosis_status": "ACCEPTED",
            "next_step": "RECOVERY_POLICY_EVALUATION",
            "recovery_policy_allowed": True,
            "automatic_payment_retry_allowed": False,
            "manual_review_required": False
        },
        "MEDIUM": {
            "diagnosis_status": "REQUIRES_VERIFICATION",
            "next_step": "ADDITIONAL_VERIFICATION",
            "recovery_policy_allowed": False,
            "automatic_payment_retry_allowed": False,
            "manual_review_required": True
        },
        "LOW": {
            "diagnosis_status": "UNCERTAIN",
            "next_step": "MANUAL_REVIEW",
            "recovery_policy_allowed": False,
            "automatic_payment_retry_allowed": False,
            "manual_review_required": True
        }
    }

    for level, expected_route in expected_routes.items():

        check(
            f"{level} confidence routing is preserved",
            routing_policy[level] == expected_route
        )

    # Verify fallback safety
    fallback_statuses = {
        "invalid_input_fallback": "INVALID_INPUT",
        "inference_failure_fallback": "INFERENCE_FAILED"
    }

    for fallback_name, expected_status in (
        fallback_statuses.items()
    ):

        fallback = confidence_policy[fallback_name]

        expected_fallback = {
            "diagnosis_status": expected_status,
            "next_step": "MANUAL_REVIEW",
            "recovery_policy_allowed": False,
            "automatic_payment_retry_allowed": False,
            "manual_review_required": True
        }

        check(
            f"{fallback_name} safety is preserved",
            fallback == expected_fallback
        )

    check(
        "Global automatic payment retry is disabled",
        confidence_policy[
            "automatic_payment_retry_allowed"
        ] is False
    )

    check(
        "Automatic retry is disabled for every route",
        all(
            route["automatic_payment_retry_allowed"]
            is False
            for route in routing_policy.values()
        )
    )

    check(
        "Calibration deployment remains not approved",
        calibration_config["deployment_status"]
        == "NOT_APPROVED"
    )

    check(
        "Confidence policy deployment remains not approved",
        confidence_policy["deployment_status"]
        == "NOT_APPROVED"
    )

    # Decode original and calibrated predictions
    original_labels = np.argmax(
        original_probabilities,
        axis=1
    )

    calibrated_labels = np.argmax(
        calibrated_probabilities,
        axis=1
    )

    original_causes = label_encoder.inverse_transform(
        original_labels
    )

    calibrated_causes = label_encoder.inverse_transform(
        calibrated_labels
    )

    check(
        "Calibrated predictions decode successfully",
        np.isin(
            calibrated_causes,
            label_encoder.classes_
        ).all()
    )

    # Build routing results
    routes = [
        routing_policy[level]
        for level in confidence_levels
    ]

    recovery_allowed = [
        route["recovery_policy_allowed"]
        for route in routes
    ]

    manual_review = [
        route["manual_review_required"]
        for route in routes
    ]

    check(
        "Recovery eligibility matches HIGH confidence",
        np.array_equal(
            recovery_allowed,
            confidence_levels == "HIGH"
        )
    )

    check(
        "Manual review matches LOW confidence",
        np.array_equal(
            manual_review,
            confidence_levels == "LOW"
        )
    )

    # Display calibration information
    print("\n" + "=" * 90)
    print("CALIBRATION INFORMATION")
    print("=" * 90)

    print(
        "Calibration method:",
        calibration_config["selected_method"]
    )

    print(
        "Calibration version:",
        calibration_config["calibration_version"]
    )

    print(
        "Policy version:",
        confidence_policy["policy_version"]
    )

    print(
        "Original probability shape:",
        original_probabilities.shape
    )

    print(
        "Calibrated probability shape:",
        calibrated_probabilities.shape
    )

    print("HIGH threshold:", high_threshold)
    print("MEDIUM enabled:", medium_policy["enabled"])
    print("Maximum entropy:", maximum_entropy)
    print("Minimum margin:", minimum_margin)

    # Display sample predictions
    prediction_results = pd.DataFrame({
        "Record": np.arange(1, len(X_sample) + 1),
        "Original_Cause": original_causes,
        "Calibrated_Cause": calibrated_causes,
        "Original_Confidence": (
            original_probabilities.max(axis=1)
        ),
        "Calibrated_Confidence": confidence,
        "Entropy": entropy,
        "Margin": margin,
        "Confidence_Level": confidence_levels,
        "Recovery_Allowed": recovery_allowed,
        "Manual_Review": manual_review
    })

    print("\n" + "=" * 90)
    print("SAMPLE CALIBRATED PREDICTIONS")
    print("=" * 90)

    print(
        prediction_results.head(10).to_string(
            index=False,
            float_format=lambda value: f"{value:.6f}"
        )
    )

    # Display confidence distribution
    print("\n" + "=" * 90)
    print("CONFIDENCE DISTRIBUTION")
    print("=" * 90)

    for level in ["HIGH", "MEDIUM", "LOW"]:

        count = int(
            np.sum(confidence_levels == level)
        )

        coverage = count / len(X_sample) * 100

        print(
            f"{level:<10} "
            f"Records: {count:<5} "
            f"Coverage: {coverage:.2f}%"
        )

    # Display calibration changes
    changed_predictions = int(
        np.sum(
            original_labels != calibrated_labels
        )
    )

    print(
        "\nPredictions changed by calibration:",
        changed_predictions
    )

    print(
        "Recovery eligible records:",
        sum(recovery_allowed)
    )

    print(
        "Manual review records:",
        sum(manual_review)
    )

    print("Automatic payment retry: DISABLED")

    # Verification summary
    total = len(results)
    passed = sum(status for _, status in results)
    failed = total - passed

    print("\n" + "=" * 90)
    print("CALIBRATION AND CONFIDENCE VERIFICATION SUMMARY")
    print("=" * 90)

    print(f"Total checks: {total}")
    print(f"Passed checks: {passed}")
    print(f"Failed checks: {failed}")

    if failed:

        print("\nFAILED CHECKS")

        for name, status in results:

            if not status:
                print(f" - {name}")

        raise RuntimeError(
            "Calibration and confidence verification failed"
        )

    print("CALIBRATION STATUS: VERIFIED")
    print("CONFIDENCE POLICY STATUS: VERIFIED")
    print("VERIFICATION STATUS: COMPLETED")
    print("=" * 90)

    return calibrator, calibration_config, confidence_policy


if __name__ == "__main__":

    try:

        preprocessor, label_encoder = verify_preprocessing()

        model = verify_model(
            preprocessor,
            label_encoder
        )

        calibrator, calibration_config, confidence_policy = (
            verify_calibration(
                model,
                label_encoder
            )
        )

    except Exception as error:

        print(f"\nERROR: {error}")
        print("VERIFICATION STATUS: FAILED")

        raise SystemExit(1)

    raise SystemExit(0)