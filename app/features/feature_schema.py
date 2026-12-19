"""Define and validate live payment feature contracts."""

from collections.abc import Mapping
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)

from app.ml.feature_engineering import (
    RAW_FEATURES,
    SELECTED_FEATURES,
    ENGINEERED_FEATURES,
    validate_feature_contract,
    validate_payment_features,
)


class PaymentFeatureSchema(BaseModel):

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        frozen=True,
        allow_inf_nan=False,
        hide_input_in_errors=True,
    )

    # Payment failure features
    error_source: str = Field(min_length=1)
    error_step: str = Field(min_length=1)
    error_reason: str = Field(min_length=1)

    # Payment transaction features
    payment_method: str = Field(min_length=1)
    amount_bucket: str = Field(min_length=1)

    # Temporal features
    hour_of_day: int = Field(ge=0, le=23)
    day_of_week: int = Field(ge=0, le=6)

    # Bank historical features
    bank_success_rate_1h: float = Field(
        ge=0.0,
        le=1.0,
    )

    bank_failure_count_1h: int = Field(
        ge=0,
    )

    # Payment method historical features
    method_success_rate_1h: float = Field(
        ge=0.0,
        le=1.0,
    )

    # Customer historical features
    customer_success_rate_30d: float = Field(
        ge=0.0,
        le=1.0,
    )

    customer_failure_count_7d: int = Field(
        ge=0,
    )

    # Contextual features
    is_month_end: bool
    is_maintenance_window: bool

    @field_validator(
        "error_source",
        "error_step",
        "error_reason",
        "payment_method",
        "amount_bucket",
    )
    @classmethod
    def validate_category(cls, value: str) -> str:

        if not value.strip():
            raise ValueError(
                "Categorical feature cannot be blank"
            )

        return value

    def to_model_input(self) -> dict[str, Any]:

        values = self.model_dump()

        return validate_payment_features(values)


def validate_schema_contract() -> None:

    validate_feature_contract()

    schema_features = tuple(
        PaymentFeatureSchema.model_fields
    )

    if schema_features != RAW_FEATURES:
        raise RuntimeError(
            "Live feature schema does not match "
            "the trained model input contract"
        )

    if len(schema_features) != 14:
        raise RuntimeError(
            "Unexpected raw feature count"
        )

    if len(SELECTED_FEATURES) != 18:
        raise RuntimeError(
            "Unexpected selected feature count"
        )

    if len(ENGINEERED_FEATURES) != 4:
        raise RuntimeError(
            "Unexpected engineered feature count"
        )


def build_feature_schema(
    features: Mapping[str, Any],
) -> PaymentFeatureSchema:

    if not isinstance(features, Mapping):
        raise TypeError(
            "Payment features must be a mapping"
        )

    values = dict(features)

    unexpected = set(values) - set(RAW_FEATURES)

    if unexpected:
        raise ValueError(
            "Unexpected payment features"
        )

    validated = validate_payment_features(
        values
    )

    return PaymentFeatureSchema.model_validate(
        validated
    )


def get_missing_features(
    features: Mapping[str, Any],
) -> tuple[str, ...]:

    if not isinstance(features, Mapping):
        raise TypeError(
            "Payment features must be a mapping"
        )

    return tuple(
        feature
        for feature in RAW_FEATURES
        if feature not in features
        or features[feature] is None
    )


def get_feature_contract() -> dict[str, Any]:

    return {
        "raw_feature_count": len(RAW_FEATURES),
        "selected_feature_count": len(
            SELECTED_FEATURES
        ),
        "engineered_feature_count": len(
            ENGINEERED_FEATURES
        ),
        "raw_features": list(RAW_FEATURES),
        "selected_features": list(
            SELECTED_FEATURES
        ),
        "engineered_features": list(
            ENGINEERED_FEATURES
        ),
        "missing_value_policy": "reject_invalid_input",
    }


# Validate the schema during initialization.
validate_schema_contract()