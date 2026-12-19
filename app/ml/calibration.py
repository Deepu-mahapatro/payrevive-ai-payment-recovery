
"""Calibrate original payment failure probabilities."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from app.core.constants import (
    FAILURE_CAUSES,
    NUMBER_OF_CLASSES,
)

from app.core.exceptions import (
    CalibrationError,
    InferenceError,
    ModelCompatibilityError,
)

from app.ml.model_registry import get_model_registry

from app.ml.classifier import (
    ClassificationResult,
    validate_probabilities,
)


@dataclass(frozen=True, slots=True)
class CalibrationResult:
    """Container for calibrated classification results."""

    probabilities: pd.DataFrame
    predicted_class_ids: np.ndarray
    predicted_causes: tuple[str, ...]
    confidences: np.ndarray
    original_predicted_causes: tuple[str, ...]
    original_confidences: np.ndarray
    prediction_changed_by_calibration: np.ndarray
    unknown_category_flags: np.ndarray
    unknown_categories: tuple[dict[str, str], ...]
    model_version: str
    calibration_version: str
    calibration_method: str

    @property
    def record_count(self) -> int:
        """Return the number of calibrated records."""

        return len(self.probabilities)

    @property
    def class_count(self) -> int:
        """Return the number of failure classes."""

        return self.probabilities.shape[1]

    @property
    def has_unknown_categories(self) -> bool:
        """Return whether unknown categories exist."""

        return bool(self.unknown_category_flags.any())


def validate_calibration_probabilities(
    probabilities: np.ndarray,
    record_count: int,
) -> None:
    """Validate calibration input or output probabilities."""

    if record_count <= 0:
        raise CalibrationError(
            "Calibration input cannot be empty"
        )

    try:
        validate_probabilities(
            probabilities,
            record_count,
        )

    except InferenceError as error:
        raise CalibrationError(
            str(error)
        ) from error


def validate_calibration_contract(artifacts) -> None:
    """Validate the fitted calibration configuration."""

    config = artifacts.calibration_config

    expected = {
        "model_version": artifacts.config.model_version,
        "calibration_version": (
            artifacts.config.calibration_version
        ),
        "selected_method": (
            artifacts.config.calibration_method
        ),
        "number_of_classes": NUMBER_OF_CLASSES,
        "class_names": list(FAILURE_CAUSES),
        "class_ids": list(range(NUMBER_OF_CLASSES)),
        "input_type": "multiclass_probabilities",
        "output_type": "multiclass_probabilities",
    }

    for name, value in expected.items():

        if config.get(name) != value:
            raise ModelCompatibilityError(
                f"Calibration contract mismatch: {name}"
            )

    if not callable(artifacts.calibrator):
        raise ModelCompatibilityError(
            "Fitted calibrator is not callable"
        )

    if tuple(
        artifacts.label_encoder.classes_
    ) != FAILURE_CAUSES:
        raise ModelCompatibilityError(
            "Calibration class order mismatch"
        )


def validate_classification_result(
    result: ClassificationResult,
) -> None:
    """Validate classification data before calibration."""

    if not isinstance(result, ClassificationResult):
        raise CalibrationError(
            "Expected a ClassificationResult object"
        )

    if not isinstance(
        result.probabilities,
        pd.DataFrame,
    ):
        raise CalibrationError(
            "Expected a probability DataFrame"
        )

    if tuple(
        result.probabilities.columns
    ) != FAILURE_CAUSES:
        raise CalibrationError(
            "Original probability column order mismatch"
        )

    count = result.record_count

    probabilities = result.probabilities.to_numpy()

    validate_calibration_probabilities(
        probabilities,
        count,
    )

    expected_ids = probabilities.argmax(axis=1)

    if (
        not isinstance(
            result.predicted_class_ids,
            np.ndarray,
        )
        or not np.issubdtype(
            result.predicted_class_ids.dtype,
            np.integer,
        )
        or not np.array_equal(
            result.predicted_class_ids,
            expected_ids,
        )
    ):
        raise CalibrationError(
            "Original predicted class mismatch"
        )

    expected_causes = tuple(
        FAILURE_CAUSES[index]
        for index in expected_ids
    )

    if result.predicted_causes != expected_causes:
        raise CalibrationError(
            "Original predicted cause mismatch"
        )

    if (
        not isinstance(
            result.original_confidences,
            np.ndarray,
        )
        or result.original_confidences.shape != (count,)
        or not np.allclose(
            result.original_confidences,
            probabilities.max(axis=1),
            rtol=0,
            atol=1e-8,
        )
    ):
        raise CalibrationError(
            "Original confidence mismatch"
        )

    flags = result.unknown_category_flags
    details = result.unknown_categories

    if (
        not isinstance(flags, np.ndarray)
        or flags.dtype != np.bool_
        or flags.shape != (count,)
    ):
        raise CalibrationError(
            "Invalid unknown category flags"
        )

    if (
        not isinstance(details, tuple)
        or len(details) != count
        or not all(
            isinstance(record, dict)
            for record in details
        )
    ):
        raise CalibrationError(
            "Invalid unknown category details"
        )

    if not np.array_equal(
        flags,
        np.asarray(
            [bool(record) for record in details],
            dtype=bool,
        ),
    ):
        raise CalibrationError(
            "Unknown category information mismatch"
        )


def apply_calibration(
    probabilities: np.ndarray,
) -> np.ndarray:
    """Apply the existing fitted probability calibrator."""

    if (
        not isinstance(probabilities, np.ndarray)
        or probabilities.ndim != 2
    ):
        raise CalibrationError(
            "Expected a two-dimensional probability array"
        )

    count = probabilities.shape[0]

    validate_calibration_probabilities(
        probabilities,
        count,
    )

    artifacts = get_model_registry().get_artifacts()

    validate_calibration_contract(artifacts)

    try:
        calibrated = np.asarray(
            artifacts.calibrator(
                probabilities.astype(
                    np.float64,
                    copy=True,
                )
            )
        )

    except Exception as error:
        raise CalibrationError(
            "Probability calibration failed"
        ) from error

    validate_calibration_probabilities(
        calibrated,
        count,
    )

    return calibrated.astype(
        np.float64,
        copy=False,
    )


def calibrate_classification(
    result: ClassificationResult,
) -> CalibrationResult:
    """Calibrate original classifier predictions."""

    validate_classification_result(result)

    artifacts = get_model_registry().get_artifacts()

    if (
        result.model_version
        != artifacts.config.model_version
    ):
        raise ModelCompatibilityError(
            "Classification model version mismatch"
        )

    calibrated = apply_calibration(
        result.probabilities.to_numpy()
    )

    class_ids = calibrated.argmax(
        axis=1
    ).astype(np.int64)

    try:
        causes = tuple(
            str(cause)
            for cause in (
                artifacts.label_encoder.inverse_transform(
                    class_ids
                )
            )
        )

    except Exception as error:
        raise CalibrationError(
            "Calibrated cause decoding failed"
        ) from error

    confidences = calibrated.max(axis=1)

    changed = (
        class_ids != result.predicted_class_ids
    )

    probability_dataframe = pd.DataFrame(
        calibrated,
        columns=list(FAILURE_CAUSES),
        index=result.probabilities.index,
    )

    return CalibrationResult(
        probabilities=probability_dataframe,
        predicted_class_ids=class_ids,
        predicted_causes=causes,
        confidences=confidences,
        original_predicted_causes=(
            result.predicted_causes
        ),
        original_confidences=(
            result.original_confidences.copy()
        ),
        prediction_changed_by_calibration=changed,
        unknown_category_flags=(
            result.unknown_category_flags.copy()
        ),
        unknown_categories=tuple(
            record.copy()
            for record in result.unknown_categories
        ),
        model_version=artifacts.config.model_version,
        calibration_version=(
            artifacts.config.calibration_version
        ),
        calibration_method=(
            artifacts.config.calibration_method
        ),
    )
