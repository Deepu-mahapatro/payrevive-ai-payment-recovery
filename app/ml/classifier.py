
"""Generate original payment failure class probabilities."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from app.core.constants import (
    FAILURE_CAUSES,
    NUMBER_OF_CLASSES,
    PROCESSED_FEATURE_COUNT,
)

from app.core.exceptions import (
    InferenceError,
    ModelCompatibilityError,
)

from app.ml.model_registry import get_model_registry

from app.ml.preprocessor import (
    PreprocessingResult,
    preprocess_payment,
    preprocess_batch,
)


@dataclass(frozen=True, slots=True)
class ClassificationResult:
    """Container for original classifier predictions."""

    probabilities: pd.DataFrame
    predicted_class_ids: np.ndarray
    predicted_causes: tuple[str, ...]
    original_confidences: np.ndarray
    unknown_category_flags: np.ndarray
    unknown_categories: tuple[dict[str, str], ...]
    model_version: str

    @property
    def record_count(self) -> int:
        """Return the number of classified records."""

        return len(self.probabilities)

    @property
    def class_count(self) -> int:
        """Return the number of failure classes."""

        return self.probabilities.shape[1]

    @property
    def has_unknown_categories(self) -> bool:
        """Return whether unknown categories exist."""

        return bool(
            self.unknown_category_flags.any()
        )


def validate_classifier_contract(
    model: Any,
    label_encoder: Any,
    expected_features: tuple[str, ...],
) -> None:
    """Validate the trained classifier contract."""

    if model.n_features_in_ != PROCESSED_FEATURE_COUNT:
        raise ModelCompatibilityError(
            "Classifier feature count mismatch"
        )

    if model.n_classes_ != NUMBER_OF_CLASSES:
        raise ModelCompatibilityError(
            "Classifier class count mismatch"
        )

    if not np.array_equal(
        model.classes_,
        np.arange(NUMBER_OF_CLASSES),
    ):
        raise ModelCompatibilityError(
            "Classifier class order mismatch"
        )

    if tuple(label_encoder.classes_) != FAILURE_CAUSES:
        raise ModelCompatibilityError(
            "Label encoder class order mismatch"
        )

    if (
        len(expected_features) != PROCESSED_FEATURE_COUNT
        or len(set(expected_features))
        != PROCESSED_FEATURE_COUNT
    ):
        raise ModelCompatibilityError(
            "Processed feature contract mismatch"
        )

    booster_features = model.get_booster().feature_names

    if (
        booster_features is not None
        and tuple(booster_features) != expected_features
    ):
        raise ModelCompatibilityError(
            "Booster feature order mismatch"
        )

    if not callable(getattr(model, "predict_proba", None)):
        raise ModelCompatibilityError(
            "Classifier probability interface unavailable"
        )


def validate_classifier_input(
    dataframe: pd.DataFrame,
    expected_features: tuple[str, ...],
) -> np.ndarray:
    """Validate and prepare numerical classifier input."""

    if not isinstance(dataframe, pd.DataFrame):
        raise InferenceError(
            "Classifier input must be a DataFrame"
        )

    if dataframe.empty:
        raise InferenceError(
            "Classifier input cannot be empty"
        )

    if not dataframe.columns.is_unique:
        raise InferenceError(
            "Duplicate classifier feature columns"
        )

    if dataframe.shape[1] != PROCESSED_FEATURE_COUNT:
        raise InferenceError(
            "Classifier input feature count mismatch"
        )

    if tuple(dataframe.columns) != expected_features:
        raise InferenceError(
            "Classifier input feature order mismatch"
        )

    for feature in dataframe.columns:

        dtype = dataframe[feature].dtype

        if (
            not pd.api.types.is_numeric_dtype(dtype)
            or pd.api.types.is_bool_dtype(dtype)
            or pd.api.types.is_complex_dtype(dtype)
        ):
            raise InferenceError(
                f"Invalid classifier feature type: {feature}"
            )

    try:
        values = dataframe.to_numpy(
            dtype=np.float64
        )

    except (TypeError, ValueError, OverflowError) as error:
        raise InferenceError(
            "Classifier input conversion failed"
        ) from error

    if not np.isfinite(values).all():
        raise InferenceError(
            "Classifier input contains non-finite values"
        )

    return values


def validate_probabilities(
    probabilities: np.ndarray,
    record_count: int,
) -> None:
    """Validate original multiclass probabilities."""

    if not isinstance(probabilities, np.ndarray):
        raise InferenceError(
            "Probabilities must be a NumPy array"
        )

    if (
        not np.issubdtype(
            probabilities.dtype,
            np.number,
        )
        or np.iscomplexobj(probabilities)
    ):
        raise InferenceError(
            "Probabilities must be real numerical values"
        )

    expected_shape = (
        record_count,
        NUMBER_OF_CLASSES,
    )

    if probabilities.shape != expected_shape:
        raise InferenceError(
            f"Unexpected probability shape: "
            f"{probabilities.shape}"
        )

    if not np.isfinite(probabilities).all():
        raise InferenceError(
            "Probabilities contain non-finite values"
        )

    if (
        np.any(probabilities < 0.0)
        or np.any(probabilities > 1.0)
    ):
        raise InferenceError(
            "Probabilities must be between 0 and 1"
        )

    if not np.allclose(
        probabilities.sum(axis=1),
        1.0,
        rtol=0.0,
        atol=1e-6,
    ):
        raise InferenceError(
            "Class probabilities must sum to one"
        )


def validate_category_information(
    result: PreprocessingResult,
) -> None:
    """Validate category information alignment."""

    flags = result.unknown_category_flags
    details = result.unknown_categories

    if (
        not isinstance(flags, np.ndarray)
        or flags.dtype != np.bool_
        or flags.shape != (result.record_count,)
    ):
        raise InferenceError(
            "Invalid unknown category flags"
        )

    if (
        not isinstance(details, tuple)
        or len(details) != result.record_count
    ):
        raise InferenceError(
            "Unknown category details count mismatch"
        )

    if not all(
        isinstance(record, dict)
        for record in details
    ):
        raise InferenceError(
            "Invalid unknown category details"
        )

    expected_flags = np.asarray(
        [bool(record) for record in details],
        dtype=bool,
    )

    if not np.array_equal(flags, expected_flags):
        raise InferenceError(
            "Unknown category information mismatch"
        )


def classify_processed_features(
    result: PreprocessingResult,
) -> ClassificationResult:
    """Classify preprocessed payment records."""

    if not isinstance(result, PreprocessingResult):
        raise InferenceError(
            "Expected a PreprocessingResult object"
        )

    artifacts = get_model_registry().get_artifacts()

    model = artifacts.model
    label_encoder = artifacts.label_encoder

    expected_features = tuple(
        artifacts.feature_metadata[
            "transformed_features"
        ]
    )

    validate_classifier_contract(
        model,
        label_encoder,
        expected_features,
    )

    model_input = validate_classifier_input(
        result.features,
        expected_features,
    )

    validate_category_information(result)

    try:
        probabilities = np.asarray(
            model.predict_proba(model_input),
            dtype=np.float64,
        )

    except Exception as error:
        raise InferenceError(
            "Classifier probability prediction failed"
        ) from error

    validate_probabilities(
        probabilities,
        len(model_input),
    )

    predicted_class_ids = np.argmax(
        probabilities,
        axis=1,
    ).astype(np.int64)

    try:
        predicted_causes = tuple(
            str(cause)
            for cause in label_encoder.inverse_transform(
                predicted_class_ids
            )
        )

    except Exception as error:
        raise InferenceError(
            "Failure cause decoding failed"
        ) from error

    original_confidences = np.max(
        probabilities,
        axis=1,
    )

    probability_dataframe = pd.DataFrame(
        probabilities,
        columns=list(FAILURE_CAUSES),
        index=result.features.index,
    )

    return ClassificationResult(
        probabilities=probability_dataframe,
        predicted_class_ids=predicted_class_ids,
        predicted_causes=predicted_causes,
        original_confidences=original_confidences,
        unknown_category_flags=(
            result.unknown_category_flags.copy()
        ),
        unknown_categories=tuple(
            record.copy()
            for record in result.unknown_categories
        ),
        model_version=artifacts.config.model_version,
    )


def classify_payment(
    payment_features: Mapping[str, Any],
) -> ClassificationResult:
    """Classify a single raw payment."""

    processed = preprocess_payment(
        payment_features
    )

    return classify_processed_features(
        processed
    )


def classify_batch(
    dataframe: pd.DataFrame,
) -> ClassificationResult:
    """Classify multiple raw payments."""

    processed = preprocess_batch(dataframe)

    return classify_processed_features(
        processed
    )
