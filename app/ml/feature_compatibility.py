"""Validate payment feature compatibility before ML inference."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.core.exceptions import FeatureValidationError
from app.ml.feature_engineering import (
    RAW_FEATURES,
    validate_payment_features,
)
from app.ml.preprocessor import preprocess_payment


@dataclass(frozen=True, slots=True)
class FeatureCompatibilityResult:
    is_compatible: bool
    compatibility_status: str
    required_feature_count: int
    available_feature_count: int
    missing_features: tuple[str, ...]
    unknown_categories: dict[str, str]
    processed_feature_count: int
    block_reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "is_compatible": self.is_compatible,
            "compatibility_status": self.compatibility_status,
            "required_feature_count": self.required_feature_count,
            "available_feature_count": self.available_feature_count,
            "missing_features": list(self.missing_features),
            "unknown_categories": dict(self.unknown_categories),
            "processed_feature_count": self.processed_feature_count,
            "block_reasons": list(self.block_reasons),
        }


def validate_feature_compatibility(
    features: Mapping[str, Any],
) -> FeatureCompatibilityResult:
    """Check completeness, validity and fitted category compatibility."""

    required_count = len(RAW_FEATURES)

    if not isinstance(features, Mapping):
        return FeatureCompatibilityResult(
            is_compatible=False,
            compatibility_status="INVALID_INPUT",
            required_feature_count=required_count,
            available_feature_count=0,
            missing_features=tuple(RAW_FEATURES),
            unknown_categories={},
            processed_feature_count=0,
            block_reasons=("INVALID_FEATURE_INPUT",),
        )

    missing_features = tuple(
        feature
        for feature in RAW_FEATURES
        if feature not in features or features[feature] is None
    )

    available_count = required_count - len(missing_features)

    if missing_features:
        return FeatureCompatibilityResult(
            is_compatible=False,
            compatibility_status="INCOMPLETE_FEATURES",
            required_feature_count=required_count,
            available_feature_count=available_count,
            missing_features=missing_features,
            unknown_categories={},
            processed_feature_count=0,
            block_reasons=("INCOMPLETE_ML_FEATURES",),
        )

    unexpected_features = set(features) - set(RAW_FEATURES)

    if unexpected_features:
        return FeatureCompatibilityResult(
            is_compatible=False,
            compatibility_status="INVALID_INPUT",
            required_feature_count=required_count,
            available_feature_count=available_count,
            missing_features=(),
            unknown_categories={},
            processed_feature_count=0,
            block_reasons=("UNEXPECTED_ML_FEATURES",),
        )

    try:
        validated_features = validate_payment_features(features)

    except FeatureValidationError:
        return FeatureCompatibilityResult(
            is_compatible=False,
            compatibility_status="INVALID_INPUT",
            required_feature_count=required_count,
            available_feature_count=available_count,
            missing_features=(),
            unknown_categories={},
            processed_feature_count=0,
            block_reasons=("INVALID_ML_FEATURE_VALUES",),
        )

    processed = preprocess_payment(validated_features)

    if processed.has_unknown_categories:
        return FeatureCompatibilityResult(
            is_compatible=False,
            compatibility_status="UNSUPPORTED_CATEGORIES",
            required_feature_count=required_count,
            available_feature_count=available_count,
            missing_features=(),
            unknown_categories=dict(
                processed.unknown_categories[0]
            ),
            processed_feature_count=processed.feature_count,
            block_reasons=("UNKNOWN_ML_CATEGORIES",),
        )

    return FeatureCompatibilityResult(
        is_compatible=True,
        compatibility_status="COMPATIBLE",
        required_feature_count=required_count,
        available_feature_count=available_count,
        missing_features=(),
        unknown_categories={},
        processed_feature_count=processed.feature_count,
        block_reasons=(),
    )