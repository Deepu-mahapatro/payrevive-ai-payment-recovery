"""Validated prediction and SHAP analytics schemas."""

from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from app.schemas.analytics import (
    AnalyticsBaseModel,
    AnalyticsMetadata,
    AnalyticsDistribution,
    PredictionAnalyticsSummary,
    Count,
)


class SHAPFeatureImportance(AnalyticsBaseModel):

    feature: str = Field(min_length=1)

    sample_count: Count

    mean_absolute_shap_value: Decimal = Field(ge=0)


class SHAPImportanceGroup(AnalyticsBaseModel):

    model_version: str

    calibration_version: str

    explained_class: str

    output_space: str

    explanation_count: Count

    features: tuple[SHAPFeatureImportance, ...]

    @model_validator(mode="after")
    def validate_features(self):

        names = [item.feature for item in self.features]

        if len(names) != len(set(names)):
            raise ValueError("Duplicate SHAP features.")

        for item in self.features:

            if not 0 < item.sample_count <= self.explanation_count:
                raise ValueError("Invalid SHAP sample count.")

        return self


class SHAPAnalyticsSummary(AnalyticsBaseModel):

    available_explanations: Count

    unavailable_explanations: Count

    invalid_explanations: Count

    explanation_coverage: Decimal | None = Field(
        default=None,
        ge=0,
        le=100,
    )

    importance_groups: tuple[SHAPImportanceGroup, ...]

    @model_validator(mode="after")
    def validate_groups(self):

        total = sum(
            group.explanation_count
            for group in self.importance_groups
        )

        if total != self.available_explanations:
            raise ValueError("SHAP explanation totals mismatch.")

        return self


class PredictionAnalyticsResponse(AnalyticsBaseModel):

    metadata: AnalyticsMetadata

    predictions: PredictionAnalyticsSummary

    diagnosis_status_distribution: AnalyticsDistribution

    predicted_cause_distribution: AnalyticsDistribution

    confidence_level_distribution: AnalyticsDistribution

    model_version_distribution: AnalyticsDistribution

    calibration_version_distribution: AnalyticsDistribution

    average_prediction_latency_ms: Decimal | None = Field(
        default=None,
        ge=0,
    )

    shap: SHAPAnalyticsSummary

    reporting_basis: Literal[
        "PREDICTION_CREATION_DATE"
    ] = "PREDICTION_CREATION_DATE"

    @model_validator(mode="after")
    def validate_totals(self):

        total = self.predictions.total_predictions

        distributions = (
            self.diagnosis_status_distribution,
            self.predicted_cause_distribution,
            self.confidence_level_distribution,
            self.model_version_distribution,
            self.calibration_version_distribution,
        )

        for distribution in distributions:

            if distribution.total != total:
                raise ValueError("Prediction distribution mismatch.")

        shap_total = (
            self.shap.available_explanations
            + self.shap.unavailable_explanations
            + self.shap.invalid_explanations
        )

        if shap_total != total:
            raise ValueError("SHAP totals mismatch.")

        if total == 0:

            if self.average_prediction_latency_ms is not None:
                raise ValueError("Latency requires evidence.")

            if self.shap.explanation_coverage is not None:
                raise ValueError("Coverage requires evidence.")

        return self