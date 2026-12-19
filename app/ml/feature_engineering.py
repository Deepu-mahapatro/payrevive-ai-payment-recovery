
"""Validate and engineer payment diagnosis features."""

import math

from collections.abc import Mapping
from numbers import Integral, Real
from typing import Any

import numpy as np
import pandas as pd

from app.core import paths
from app.core.config import load_json_config
from app.core.constants import (
    RAW_FEATURE_COUNT,
    ENGINEERED_FEATURE_COUNT,
)
from app.core.exceptions import (
    FeatureValidationError,
    ConfigurationError,
)


# Load the original feature contract
_feature_metadata = load_json_config(
    paths.FEATURE_METADATA_PATH
)

SELECTED_FEATURES = tuple(
    _feature_metadata["selected_features"]
)

ENGINEERED_FEATURES = tuple(
    _feature_metadata["engineered_features"]
)

RAW_FEATURES = tuple(
    feature
    for feature in SELECTED_FEATURES
    if feature not in ENGINEERED_FEATURES
)

CATEGORICAL_FEATURES = tuple(
    _feature_metadata["categorical_features"]
)

BOOLEAN_FEATURES = tuple(
    _feature_metadata["boolean_features"]
)

INTEGER_FEATURES = (
    "hour_of_day",
    "day_of_week",
    "bank_failure_count_1h",
    "customer_failure_count_7d",
)

RATE_FEATURES = (
    "bank_success_rate_1h",
    "method_success_rate_1h",
    "customer_success_rate_30d",
)

COUNT_FEATURES = (
    "bank_failure_count_1h",
    "customer_failure_count_7d",
)


def validate_feature_contract() -> None:
    """Validate the saved feature structure."""

    if len(RAW_FEATURES) != RAW_FEATURE_COUNT:
        raise ConfigurationError(
            "Raw feature count mismatch"
        )

    if len(SELECTED_FEATURES) != ENGINEERED_FEATURE_COUNT:
        raise ConfigurationError(
            "Selected feature count mismatch"
        )

    if ENGINEERED_FEATURES != (
        "hour_sin",
        "hour_cos",
        "day_sin",
        "day_cos",
    ):
        raise ConfigurationError(
            "Unexpected engineered feature contract"
        )

    expected_raw = (
        CATEGORICAL_FEATURES
        + INTEGER_FEATURES
        + RATE_FEATURES
        + BOOLEAN_FEATURES
    )

    if (
        len(expected_raw) != len(RAW_FEATURES)
        or set(expected_raw) != set(RAW_FEATURES)
    ):
        raise ConfigurationError(
            "Raw feature contract mismatch"
        )

    if len(set(SELECTED_FEATURES)) != len(SELECTED_FEATURES):
        raise ConfigurationError(
            "Duplicate selected features"
        )


def validate_categorical(
    feature: str,
    value: Any,
) -> str:
    """Validate a categorical feature."""

    if not isinstance(value, str):
        raise FeatureValidationError(
            f"{feature} must be a string"
        )

    if not value.strip():
        raise FeatureValidationError(
            f"{feature} cannot be empty"
        )

    return value


def validate_integer(
    feature: str,
    value: Any,
) -> int:
    """Validate an integer feature."""

    if isinstance(value, (bool, np.bool_)):
        raise FeatureValidationError(
            f"{feature} cannot be boolean"
        )

    if not isinstance(value, Integral):
        raise FeatureValidationError(
            f"{feature} must be an integer"
        )

    value = int(value)

    if feature == "hour_of_day":
        if not 0 <= value <= 23:
            raise FeatureValidationError(
                "hour_of_day must be between 0 and 23"
            )

    elif feature == "day_of_week":
        if not 0 <= value <= 6:
            raise FeatureValidationError(
                "day_of_week must be between 0 and 6"
            )

    elif feature in COUNT_FEATURES:
        if value < 0:
            raise FeatureValidationError(
                f"{feature} cannot be negative"
            )

    return value


def validate_rate(
    feature: str,
    value: Any,
) -> float:
    """Validate a probability or success rate."""

    if isinstance(value, (bool, np.bool_)):
        raise FeatureValidationError(
            f"{feature} cannot be boolean"
        )

    if not isinstance(value, Real):
        raise FeatureValidationError(
            f"{feature} must be numerical"
        )

    try:
        value = float(value)
    except (OverflowError, ValueError) as error:
        raise FeatureValidationError(
            f"{feature} must be finite"
        ) from error

    if not math.isfinite(value):
        raise FeatureValidationError(
            f"{feature} must be finite"
        )

    if not 0.0 <= value <= 1.0:
        raise FeatureValidationError(
            f"{feature} must be between 0 and 1"
        )

    return value


def validate_boolean(
    feature: str,
    value: Any,
) -> bool:
    """Validate a boolean feature."""

    if not isinstance(value, (bool, np.bool_)):
        raise FeatureValidationError(
            f"{feature} must be boolean"
        )

    return bool(value)


def validate_payment_features(
    payment_features: Mapping[str, Any],
) -> dict[str, Any]:
    """Validate and normalize raw payment features."""

    if not isinstance(payment_features, Mapping):
        raise FeatureValidationError(
            "Payment features must be a mapping"
        )

    missing = [
        feature
        for feature in RAW_FEATURES
        if feature not in payment_features
    ]

    if missing:
        raise FeatureValidationError(
            "Missing required features: "
            + ", ".join(missing)
        )

    validated = {}

    for feature in RAW_FEATURES:
        value = payment_features[feature]

        if feature in CATEGORICAL_FEATURES:
            validated[feature] = validate_categorical(
                feature,
                value,
            )

        elif feature in INTEGER_FEATURES:
            validated[feature] = validate_integer(
                feature,
                value,
            )

        elif feature in RATE_FEATURES:
            validated[feature] = validate_rate(
                feature,
                value,
            )

        elif feature in BOOLEAN_FEATURES:
            validated[feature] = validate_boolean(
                feature,
                value,
            )

        else:
            raise ConfigurationError(
                f"Unsupported feature: {feature}"
            )

    return validated


def generate_cyclical_features(
    dataframe: pd.DataFrame,
) -> pd.DataFrame:
    """Generate hour and day cyclical features."""

    result = dataframe.copy()

    result["hour_sin"] = np.sin(
        2 * np.pi * result["hour_of_day"] / 24
    )

    result["hour_cos"] = np.cos(
        2 * np.pi * result["hour_of_day"] / 24
    )

    result["day_sin"] = np.sin(
        2 * np.pi * result["day_of_week"] / 7
    )

    result["day_cos"] = np.cos(
        2 * np.pi * result["day_of_week"] / 7
    )

    return result


def engineer_payment_features(
    payment_features: Mapping[str, Any],
) -> pd.DataFrame:
    """Prepare one payment for model preprocessing."""

    validated = validate_payment_features(
        payment_features
    )

    dataframe = pd.DataFrame(
        [validated],
        columns=list(RAW_FEATURES),
    )

    engineered = generate_cyclical_features(
        dataframe
    )

    return engineered.loc[
        :,
        list(SELECTED_FEATURES),
    ]


def engineer_batch_features(
    dataframe: pd.DataFrame,
) -> pd.DataFrame:
    """Prepare multiple payments for preprocessing."""

    if not isinstance(dataframe, pd.DataFrame):
        raise FeatureValidationError(
            "Batch input must be a DataFrame"
        )

    if dataframe.empty:
        raise FeatureValidationError(
            "Batch input cannot be empty"
        )

    if not dataframe.columns.is_unique:
        raise FeatureValidationError(
            "Duplicate input columns are not allowed"
        )

    missing = [
        feature
        for feature in RAW_FEATURES
        if feature not in dataframe.columns
    ]

    if missing:
        raise FeatureValidationError(
            "Missing required features: "
            + ", ".join(missing)
        )

    validated_records = []

    for position, record in enumerate(
        dataframe.to_dict(orient="records")
    ):
        try:
            validated_records.append(
                validate_payment_features(record)
            )

        except FeatureValidationError as error:
            raise FeatureValidationError(
                f"Invalid record at position {position}: "
                f"{error}"
            ) from error

    validated = pd.DataFrame(
        validated_records,
        columns=list(RAW_FEATURES),
        index=dataframe.index,
    )

    engineered = generate_cyclical_features(
        validated
    )

    return engineered.loc[
        :,
        list(SELECTED_FEATURES),
    ]


# Validate the feature contract during initialization
validate_feature_contract()
