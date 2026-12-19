
"""Load and validate trained machine learning artifacts."""

import hashlib
import subprocess
import sys

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cloudpickle
import joblib
import numpy as np

from sklearn.utils.validation import check_is_fitted
from xgboost import XGBClassifier

from app.core import paths
from app.core.config import (
    ModelConfig,
    load_json_config,
    load_model_config,
)
from app.core.constants import (
    FAILURE_CAUSES,
    RAW_FEATURE_COUNT,
    ENGINEERED_FEATURE_COUNT,
    PROCESSED_FEATURE_COUNT,
    NUMBER_OF_CLASSES,
)
from app.core.exceptions import (
    ArtifactNotFoundError,
    ArtifactIntegrityError,
    ArtifactLoadingError,
    ModelCompatibilityError,
)


@dataclass(frozen=True, slots=True)
class ModelArtifacts:
    """Container for loaded model components."""

    model: Any
    preprocessor: Any
    label_encoder: Any
    calibrator: Any
    shap_pipeline: dict[str, Any]

    config: ModelConfig

    model_metadata: dict[str, Any]
    feature_metadata: dict[str, Any]
    label_mapping: dict[str, Any]
    calibration_config: dict[str, Any]
    confidence_policy: dict[str, Any]
    shap_config: dict[str, Any]


def calculate_sha256(path: Path) -> str:
    """Calculate the SHA-256 checksum of a file."""

    digest = hashlib.sha256()

    with path.open("rb") as file:
        for chunk in iter(
            lambda: file.read(1024 * 1024),
            b"",
        ):
            digest.update(chunk)

    return digest.hexdigest()


def require_file(path: Path) -> None:
    """Ensure that an artifact exists and is not empty."""

    if not path.is_file():
        raise ArtifactNotFoundError(
            f"Artifact not found: {path}"
        )

    if path.stat().st_size == 0:
        raise ArtifactIntegrityError(
            f"Empty artifact: {path}"
        )


def verify_checksum(
    path: Path,
    expected_checksum: str,
) -> None:
    """Compare an artifact with its expected checksum."""

    require_file(path)

    actual_checksum = calculate_sha256(path)

    if actual_checksum != expected_checksum:
        raise ArtifactIntegrityError(
            f"Checksum mismatch: {path.name}"
        )


def verify_artifact_integrity() -> None:
    """Run the existing artifact integrity verifier."""

    script = (
        paths.SCRIPTS_DIR
        / "verify_artifact_integrity.py"
    )

    require_file(script)

    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=paths.PROJECT_ROOT,
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        raise ArtifactIntegrityError(
            "Artifact integrity verification failed.\n"
            f"{result.stdout}\n{result.stderr}"
        )


def load_joblib_artifact(path: Path) -> Any:
    """Load a trusted joblib artifact."""

    require_file(path)

    try:
        return joblib.load(path)

    except Exception as error:
        raise ArtifactLoadingError(
            f"Unable to load artifact: {path.name}"
        ) from error


def load_pickle_artifact(path: Path) -> Any:
    """Load a trusted cloudpickle artifact."""

    require_file(path)

    try:
        with path.open("rb") as file:
            return cloudpickle.load(file)

    except Exception as error:
        raise ArtifactLoadingError(
            f"Unable to load artifact: {path.name}"
        ) from error


def load_native_model() -> XGBClassifier:
    """Load the native XGBoost model."""

    require_file(paths.NATIVE_MODEL_PATH)

    try:
        model = XGBClassifier()

        model.load_model(
            str(paths.NATIVE_MODEL_PATH)
        )

        return model

    except Exception as error:
        raise ArtifactLoadingError(
            "Unable to load native XGBoost model"
        ) from error


def require_compatibility(
    condition: bool,
    message: str,
) -> None:
    """Raise an error when compatibility validation fails."""

    if not condition:
        raise ModelCompatibilityError(message)


def validate_model_artifacts(
    artifacts: ModelArtifacts,
) -> None:
    """Validate loaded components against saved metadata."""

    model = artifacts.model
    preprocessor = artifacts.preprocessor
    encoder = artifacts.label_encoder
    calibrator = artifacts.calibrator

    model_metadata = artifacts.model_metadata
    feature_metadata = artifacts.feature_metadata
    label_mapping = artifacts.label_mapping
    calibration = artifacts.calibration_config
    confidence = artifacts.confidence_policy
    shap_config = artifacts.shap_config
    shap_pipeline = artifacts.shap_pipeline

    expected_classes = tuple(FAILURE_CAUSES)
    expected_ids = tuple(range(NUMBER_OF_CLASSES))

    selected_features = tuple(
        feature_metadata["selected_features"]
    )

    processed_features = tuple(
        feature_metadata["transformed_features"]
    )

    engineered_features = set(
        feature_metadata["engineered_features"]
    )

    raw_features = tuple(
        feature
        for feature in selected_features
        if feature not in engineered_features
    )

    # Validate fitted components
    check_is_fitted(preprocessor)
    check_is_fitted(encoder)

    require_compatibility(
        isinstance(model, XGBClassifier),
        "Unexpected classifier type",
    )

    require_compatibility(
        callable(getattr(model, "predict_proba", None)),
        "Classifier probability prediction unavailable",
    )

    require_compatibility(
        callable(calibrator),
        "Calibrator must be callable",
    )

    # Validate feature dimensions
    require_compatibility(
        len(raw_features) == RAW_FEATURE_COUNT,
        "Raw feature count mismatch",
    )

    require_compatibility(
        len(selected_features) == ENGINEERED_FEATURE_COUNT,
        "Engineered feature count mismatch",
    )

    require_compatibility(
        len(processed_features) == PROCESSED_FEATURE_COUNT,
        "Processed feature count mismatch",
    )

    require_compatibility(
        preprocessor.n_features_in_
        == ENGINEERED_FEATURE_COUNT,
        "Preprocessor input dimension mismatch",
    )

    require_compatibility(
        model.n_features_in_ == PROCESSED_FEATURE_COUNT,
        "Classifier input dimension mismatch",
    )

    # Validate feature ordering
    require_compatibility(
        tuple(preprocessor.feature_names_in_)
        == selected_features,
        "Preprocessor input feature order mismatch",
    )

    require_compatibility(
        tuple(preprocessor.get_feature_names_out())
        == processed_features,
        "Preprocessor output feature order mismatch",
    )

    require_compatibility(
        tuple(model_metadata["input_features"])
        == processed_features,
        "Model metadata feature order mismatch",
    )

    require_compatibility(
        tuple(model_metadata["selected_engineered_features"])
        == selected_features,
        "Selected feature order mismatch",
    )

    model_feature_names = (
        model.get_booster().feature_names
    )

    if model_feature_names is not None:
        require_compatibility(
            tuple(model_feature_names)
            == processed_features,
            "Classifier feature order mismatch",
        )

    # Validate failure classes
    require_compatibility(
        tuple(encoder.classes_) == expected_classes,
        "Label encoder class order mismatch",
    )

    require_compatibility(
        tuple(model.classes_) == expected_ids,
        "Classifier class ID mismatch",
    )

    require_compatibility(
        model.n_classes_ == NUMBER_OF_CLASSES,
        "Classifier class count mismatch",
    )

    require_compatibility(
        tuple(label_mapping["classes"])
        == expected_classes,
        "Label mapping class order mismatch",
    )

    require_compatibility(
        label_mapping["label_mapping"]
        == {
            cause: index
            for index, cause in enumerate(expected_classes)
        },
        "Label mapping mismatch",
    )

    require_compatibility(
        tuple(model_metadata["target_classes"])
        == expected_classes,
        "Model metadata class mismatch",
    )

    require_compatibility(
        tuple(model_metadata["target_class_ids"])
        == expected_ids,
        "Model metadata class ID mismatch",
    )

    require_compatibility(
        tuple(calibration["class_names"])
        == expected_classes,
        "Calibration class order mismatch",
    )

    require_compatibility(
        tuple(calibration["class_ids"]) == expected_ids,
        "Calibration class ID mismatch",
    )

    # Validate model and calibration versions
    require_compatibility(
        model_metadata["model_version"]
        == artifacts.config.model_version
        == shap_config["model_version"],
        "Model version mismatch",
    )

    require_compatibility(
        calibration["selected_method"]
        == shap_config["calibration_method"]
        == artifacts.config.calibration_method,
        "Calibration method mismatch",
    )

    # Validate SHAP compatibility
    require_compatibility(
        isinstance(shap_pipeline, dict),
        "Invalid SHAP pipeline structure",
    )

    require_compatibility(
        callable(
            shap_pipeline.get("explanation_function")
        ),
        "SHAP explanation function unavailable",
    )

    require_compatibility(
        callable(
            shap_pipeline.get("shap_generation_function")
        ),
        "SHAP generation function unavailable",
    )

    require_compatibility(
        tuple(shap_pipeline["class_names"])
        == expected_classes,
        "SHAP class order mismatch",
    )

    require_compatibility(
        tuple(shap_pipeline["raw_features"])
        == raw_features
        == tuple(shap_config["raw_features"]),
        "SHAP raw feature order mismatch",
    )

    require_compatibility(
        tuple(shap_pipeline["processed_features"])
        == processed_features
        == tuple(shap_config["processed_features"]),
        "SHAP processed feature order mismatch",
    )

    require_compatibility(
        shap_pipeline["output_space"]
        == shap_config["output_space"]
        == "Raw Class Margin",
        "SHAP output space mismatch",
    )

    require_compatibility(
        shap_config["confidence_policy"] == confidence,
        "Embedded confidence policy mismatch",
    )

    # Validate calibrator output
    probabilities = np.full(
        (1, NUMBER_OF_CLASSES),
        1.0 / NUMBER_OF_CLASSES,
        dtype=np.float64,
    )

    calibrated = np.asarray(
        calibrator(probabilities.copy()),
        dtype=np.float64,
    )

    require_compatibility(
        calibrated.shape == probabilities.shape,
        "Calibrator output shape mismatch",
    )

    require_compatibility(
        np.isfinite(calibrated).all(),
        "Non-finite calibrated probabilities",
    )

    require_compatibility(
        np.all((calibrated >= 0) & (calibrated <= 1)),
        "Invalid calibrated probability range",
    )

    require_compatibility(
        np.allclose(
            calibrated.sum(axis=1),
            1.0,
            atol=1e-6,
        ),
        "Calibrated probabilities must sum to one",
    )

    # Validate safety restrictions
    for configuration in (
        confidence,
        shap_config,
    ):
        require_compatibility(
            configuration["automatic_payment_retry_allowed"]
            is False,
            "Automatic payment retry must remain disabled",
        )

    for configuration in (
        calibration,
        confidence,
        shap_config,
    ):
        require_compatibility(
            configuration["deployment_status"]
            == "NOT_APPROVED",
            "Unexpected deployment status",
        )


def load_model_artifacts() -> ModelArtifacts:
    """Verify, load and validate the complete model bundle."""

    required_files = (
        paths.MODEL_PATH,
        paths.NATIVE_MODEL_PATH,
        paths.PREPROCESSOR_PATH,
        paths.LABEL_ENCODER_PATH,
        paths.CALIBRATOR_PATH,
        paths.SHAP_PIPELINE_PATH,
        paths.MODEL_METADATA_PATH,
        paths.FEATURE_METADATA_PATH,
        paths.LABEL_MAPPING_PATH,
        paths.CALIBRATION_CONFIG_PATH,
        paths.CONFIDENCE_POLICY_PATH,
        paths.SHAP_CONFIG_PATH,
    )

    for path in required_files:
        require_file(path)

    # Verify integrity before deserialization
    verify_artifact_integrity()

    calibration = load_json_config(
        paths.CALIBRATION_CONFIG_PATH
    )

    checksum_dependencies = {
        paths.MODEL_PATH: "model_sha256",
        paths.PREPROCESSOR_PATH: "preprocessor_sha256",
        paths.LABEL_ENCODER_PATH: "label_encoder_sha256",
        paths.CALIBRATOR_PATH: "calibrator_sha256",
    }

    for path, key in checksum_dependencies.items():
        verify_checksum(path, calibration[key])

    verify_checksum(
        paths.SHAP_PIPELINE_PATH,
        "b7ed8579067e5beedbd70a6d2bf865e5e"
        "fe883c99357108853f02caf252fc433",
    )

    # Load trained components
    artifacts = ModelArtifacts(
        model=load_native_model(),

        preprocessor=load_joblib_artifact(
            paths.PREPROCESSOR_PATH
        ),

        label_encoder=load_joblib_artifact(
            paths.LABEL_ENCODER_PATH
        ),

        calibrator=load_pickle_artifact(
            paths.CALIBRATOR_PATH
        ),

        shap_pipeline=load_pickle_artifact(
            paths.SHAP_PIPELINE_PATH
        ),

        config=load_model_config(),

        model_metadata=load_json_config(
            paths.MODEL_METADATA_PATH
        ),

        feature_metadata=load_json_config(
            paths.FEATURE_METADATA_PATH
        ),

        label_mapping=load_json_config(
            paths.LABEL_MAPPING_PATH
        ),

        calibration_config=calibration,

        confidence_policy=load_json_config(
            paths.CONFIDENCE_POLICY_PATH
        ),

        shap_config=load_json_config(
            paths.SHAP_CONFIG_PATH
        ),
    )

    try:
        validate_model_artifacts(artifacts)

    except ModelCompatibilityError:
        raise

    except Exception as error:
        raise ModelCompatibilityError(
            "Model compatibility validation failed"
        ) from error

    return artifacts
