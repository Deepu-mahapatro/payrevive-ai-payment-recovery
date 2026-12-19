
"""Transform engineered payment features for model inference."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder

from app.core.constants import (
    ENGINEERED_FEATURE_COUNT,
    PROCESSED_FEATURE_COUNT,
)

from app.core.exceptions import (
    PreprocessingError,
    ModelCompatibilityError,
)

from app.ml.feature_engineering import (
    SELECTED_FEATURES,
    CATEGORICAL_FEATURES,
    engineer_payment_features,
    engineer_batch_features,
)

from app.ml.model_registry import (
    get_model_registry,
)


@dataclass(frozen=True, slots=True)
class PreprocessingResult:
    """Container for processed payment features."""

    features: pd.DataFrame
    unknown_category_flags: np.ndarray
    unknown_categories: tuple[dict[str, str], ...]

    @property
    def record_count(self) -> int:
        """Return the number of processed records."""

        return len(self.features)

    @property
    def feature_count(self) -> int:
        """Return the number of processed features."""

        return self.features.shape[1]

    @property
    def has_unknown_categories(self) -> bool:
        """Return whether any unknown category exists."""

        return bool(
            self.unknown_category_flags.any()
        )


def get_fitted_categories(
    preprocessor: Any,
) -> dict[str, frozenset[str]]:
    """Retrieve categories from the fitted encoder."""

    categories = {}

    for step in preprocessor.named_steps.values():

        if not isinstance(step, ColumnTransformer):
            continue

        for _, transformer, columns in step.transformers_:

            components = (
                transformer.named_steps.values()
                if hasattr(transformer, "named_steps")
                else [transformer]
            )

            for component in components:

                if not isinstance(
                    component,
                    OneHotEncoder,
                ):
                    continue

                if component.handle_unknown != "ignore":
                    raise ModelCompatibilityError(
                        "Unexpected unknown category policy"
                    )

                if len(columns) != len(component.categories_):
                    raise ModelCompatibilityError(
                        "Encoder category dimension mismatch"
                    )

                for column, values in zip(
                    columns,
                    component.categories_,
                ):
                    categories[column] = frozenset(
                        str(value)
                        for value in values
                    )

    if set(categories) != set(CATEGORICAL_FEATURES):
        raise ModelCompatibilityError(
            "Fitted categorical feature mismatch"
        )

    return categories


def validate_engineered_input(
    dataframe: pd.DataFrame,
) -> None:
    """Validate engineered feature structure and values."""

    if not isinstance(dataframe, pd.DataFrame):
        raise PreprocessingError(
            "Engineered input must be a DataFrame"
        )

    if dataframe.empty:
        raise PreprocessingError(
            "Engineered input cannot be empty"
        )

    if not dataframe.columns.is_unique:
        raise PreprocessingError(
            "Duplicate engineered columns"
        )

    if dataframe.shape[1] != ENGINEERED_FEATURE_COUNT:
        raise PreprocessingError(
            "Engineered feature count mismatch"
        )

    if tuple(dataframe.columns) != SELECTED_FEATURES:
        raise PreprocessingError(
            "Engineered feature order mismatch"
        )

    if dataframe.isna().any().any():
        raise PreprocessingError(
            "Missing engineered feature values"
        )

    for feature in CATEGORICAL_FEATURES:

        valid = dataframe[feature].map(
            lambda value: (
                isinstance(value, str)
                and bool(value.strip())
            )
        )

        if not valid.all():
            raise PreprocessingError(
                f"Invalid categorical feature: {feature}"
            )

    for feature in (
        "is_month_end",
        "is_maintenance_window",
    ):
        if not pd.api.types.is_bool_dtype(
            dataframe[feature]
        ):
            raise PreprocessingError(
                f"Invalid boolean feature: {feature}"
            )

    numerical_columns = [
        feature
        for feature in SELECTED_FEATURES
        if feature not in CATEGORICAL_FEATURES
        and feature not in (
            "is_month_end",
            "is_maintenance_window",
        )
    ]

    for feature in numerical_columns:

        if (
            not pd.api.types.is_numeric_dtype(
                dataframe[feature]
            )
            or pd.api.types.is_bool_dtype(
                dataframe[feature]
            )
            or pd.api.types.is_complex_dtype(
                dataframe[feature]
            )
        ):
            raise PreprocessingError(
                f"Invalid numerical feature: {feature}"
            )

    numerical_values = dataframe[
        numerical_columns
    ].to_numpy(dtype=np.float64)

    if not np.isfinite(numerical_values).all():
        raise PreprocessingError(
            "Non-finite engineered feature values"
        )


def detect_unknown_categories(
    dataframe: pd.DataFrame,
    fitted_categories: dict[str, frozenset[str]],
) -> tuple[
    np.ndarray,
    tuple[dict[str, str], ...],
]:
    """Identify unknown categorical values per record."""

    flags = np.zeros(
        len(dataframe),
        dtype=bool,
    )

    unknown_records = []

    for position, record in enumerate(
        dataframe[list(CATEGORICAL_FEATURES)]
        .to_dict(orient="records")
    ):

        unknown = {}

        for feature in CATEGORICAL_FEATURES:

            value = record[feature]

            if value not in fitted_categories[feature]:
                unknown[feature] = value

        flags[position] = bool(unknown)

        unknown_records.append(unknown)

    return flags, tuple(unknown_records)


def validate_processed_output(
    values: np.ndarray,
    record_count: int,
) -> None:
    """Validate the transformed numerical output."""

    expected_shape = (
        record_count,
        PROCESSED_FEATURE_COUNT,
    )

    if values.shape != expected_shape:
        raise PreprocessingError(
            f"Unexpected processed shape: {values.shape}"
        )

    if not np.isfinite(values).all():
        raise PreprocessingError(
            "Processed features contain non-finite values"
        )


def preprocess_engineered_features(
    dataframe: pd.DataFrame,
) -> PreprocessingResult:
    """Transform validated engineered payment features."""

    validate_engineered_input(dataframe)

    artifacts = (
        get_model_registry().get_artifacts()
    )

    preprocessor = artifacts.preprocessor

    expected_features = tuple(
        artifacts.feature_metadata[
            "transformed_features"
        ]
    )

    actual_features = tuple(
        preprocessor.get_feature_names_out()
    )

    if actual_features != expected_features:
        raise ModelCompatibilityError(
            "Processed feature order mismatch"
        )

    if len(actual_features) != PROCESSED_FEATURE_COUNT:
        raise ModelCompatibilityError(
            "Processed feature count mismatch"
        )

    fitted_categories = get_fitted_categories(
        preprocessor
    )

    flags, unknown_categories = (
        detect_unknown_categories(
            dataframe,
            fitted_categories,
        )
    )

    try:
        transformed = preprocessor.transform(
            dataframe
        )

        values = np.asarray(
            transformed,
            dtype=np.float64,
        )

    except Exception as error:
        raise PreprocessingError(
            "Payment feature transformation failed"
        ) from error

    validate_processed_output(
        values,
        len(dataframe),
    )

    processed = pd.DataFrame(
        values,
        columns=list(expected_features),
        index=dataframe.index,
    )

    return PreprocessingResult(
        features=processed,
        unknown_category_flags=flags,
        unknown_categories=unknown_categories,
    )


def preprocess_payment(
    payment_features: Mapping[str, Any],
) -> PreprocessingResult:
    """Engineer and preprocess one payment."""

    engineered = engineer_payment_features(
        payment_features
    )

    return preprocess_engineered_features(
        engineered
    )


def preprocess_batch(
    dataframe: pd.DataFrame,
) -> PreprocessingResult:
    """Engineer and preprocess multiple payments."""

    engineered = engineer_batch_features(
        dataframe
    )

    return preprocess_engineered_features(
        engineered
    )
