
"""Centralized project and artifact paths."""

from pathlib import Path


# Project directories
PROJECT_ROOT = Path(__file__).resolve().parents[2]

APP_DIR = PROJECT_ROOT / "app"
DATA_DIR = PROJECT_ROOT / "data"
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
NOTEBOOKS_DIR = PROJECT_ROOT / "notebooks"
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
TESTS_DIR = PROJECT_ROOT / "tests"

# Artifact directories
MODELS_DIR = ARTIFACTS_DIR / "models"
PREPROCESSORS_DIR = ARTIFACTS_DIR / "preprocessors"
CALIBRATION_DIR = ARTIFACTS_DIR / "calibration"
METADATA_DIR = ARTIFACTS_DIR / "metadata"
METRICS_DIR = ARTIFACTS_DIR / "metrics"
PLOTS_DIR = ARTIFACTS_DIR / "plots"

# Model artifacts
MODEL_PATH = MODELS_DIR / "selected_model.joblib"
NATIVE_MODEL_PATH = MODELS_DIR / "selected_model.json"

PREPROCESSOR_PATH = (
    PREPROCESSORS_DIR / "preprocessor.joblib"
)

LABEL_ENCODER_PATH = (
    PREPROCESSORS_DIR / "label_encoder.joblib"
)

# Calibration artifacts
CALIBRATOR_PATH = (
    CALIBRATION_DIR / "selected_calibrator.pkl"
)

CALIBRATION_CONFIG_PATH = (
    CALIBRATION_DIR / "calibration_config.json"
)

CONFIDENCE_POLICY_PATH = (
    CALIBRATION_DIR / "confidence_policy.json"
)

# Model metadata
FEATURE_METADATA_PATH = (
    METADATA_DIR / "feature_metadata.json"
)

LABEL_MAPPING_PATH = (
    METADATA_DIR / "label_mapping.json"
)

MODEL_METADATA_PATH = (
    METADATA_DIR / "selected_model_metadata.json"
)

SHAP_CONFIG_PATH = (
    METADATA_DIR / "shap_explainability_config.json"
)

SHAP_FEATURE_MAPPING_PATH = (
    METADATA_DIR / "shap_feature_mapping.json"
)

SHAP_MANIFEST_PATH = (
    METADATA_DIR / "shap_artifact_manifest.json"
)

RECOVERY_MANIFEST_PATH = (
    METADATA_DIR / "recovery_artifact_manifest.json"
)

# Processed datasets
PROCESSED_DATA_DIR = DATA_DIR / "processed"

VALIDATION_FEATURES_PATH = (
    PROCESSED_DATA_DIR / "X_validation.csv"
)

VALIDATION_LABELS_PATH = (
    PROCESSED_DATA_DIR / "y_validation.csv"
)

# Environment metadata
MIGRATION_METADATA_PATH = (
    PROJECT_ROOT / "migration_environment.json"
)

REQUIREMENTS_PATH = PROJECT_ROOT / "requirements.txt"

# SHAP explanation artifacts
SHAP_PIPELINE_PATH = (
    MODELS_DIR / "shap_explanation_pipeline.pkl"
)

SHAP_RELOAD_TEST_INPUTS_PATH = (
    METADATA_DIR / "shap_reload_test_inputs.json"
)