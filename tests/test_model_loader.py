"""Verify trained model artifacts and model loading."""

import joblib
import numpy as np
import pytest

from app.core.paths import (
    MODEL_PATH,
    NATIVE_MODEL_PATH,
    PREPROCESSOR_PATH,
    LABEL_ENCODER_PATH,
    CALIBRATOR_PATH,
)

from app.core.constants import (
    FAILURE_CAUSES,
    PROCESSED_FEATURE_COUNT,
)

from app.ml.diagnosis_pipeline import diagnose_payment


@pytest.fixture(scope="module")
def trained_model():
    return joblib.load(MODEL_PATH)


@pytest.fixture(scope="module")
def trained_preprocessor():
    return joblib.load(PREPROCESSOR_PATH)


@pytest.fixture(scope="module")
def trained_label_encoder():
    return joblib.load(LABEL_ENCODER_PATH)


@pytest.mark.unit
@pytest.mark.parametrize(
    "path",
    [
        MODEL_PATH,
        NATIVE_MODEL_PATH,
        PREPROCESSOR_PATH,
        LABEL_ENCODER_PATH,
        CALIBRATOR_PATH,
    ],
)
def test_artifact_exists(path):
    assert path.is_file()
    assert path.stat().st_size > 0


@pytest.mark.unit
def test_model_loading(trained_model):
    assert trained_model is not None
    assert callable(trained_model.predict)
    assert callable(trained_model.predict_proba)


@pytest.mark.unit
def test_model_feature_count(trained_model):
    assert (
        trained_model.n_features_in_
        == PROCESSED_FEATURE_COUNT
        == 44
    )


@pytest.mark.unit
def test_model_class_count(trained_model):
    assert len(trained_model.classes_) == 7


@pytest.mark.unit
def test_model_class_indices(trained_model):
    np.testing.assert_array_equal(
        trained_model.classes_,
        np.arange(7),
    )


@pytest.mark.unit
def test_preprocessor_loading(trained_preprocessor):
    assert trained_preprocessor is not None
    assert callable(trained_preprocessor.transform)


@pytest.mark.unit
def test_preprocessor_output_features(
    trained_preprocessor,
):
    names = trained_preprocessor.get_feature_names_out()

    assert len(names) == 44
    assert len(set(names)) == 44


@pytest.mark.unit
def test_label_encoder_classes(trained_label_encoder):
    assert tuple(
        trained_label_encoder.classes_
    ) == tuple(FAILURE_CAUSES)


@pytest.mark.unit
@pytest.mark.parametrize("index", range(7))
def test_label_encoding_roundtrip(
    trained_label_encoder,
    index,
):
    label = trained_label_encoder.inverse_transform(
        [index]
    )[0]

    encoded = trained_label_encoder.transform(
        [label]
    )[0]

    assert encoded == index
    assert label in FAILURE_CAUSES


@pytest.mark.unit
def test_calibrator_loading():
    calibrator = joblib.load(CALIBRATOR_PATH)

    assert calibrator is not None


@pytest.mark.regression
def test_native_model_loading():
    from xgboost import XGBClassifier

    model = XGBClassifier()

    model.load_model(NATIVE_MODEL_PATH)

    assert model.n_features_in_ == 44
    assert len(model.classes_) == 7


@pytest.mark.integration
def test_loaded_model_inference(payment_features):
    result = diagnose_payment(payment_features)

    assert result["predicted_cause"] in FAILURE_CAUSES
    assert result["explanation_status"] == "AVAILABLE"
    assert 0 <= result["confidence"] <= 1
    assert result["automatic_payment_retry_allowed"] is False