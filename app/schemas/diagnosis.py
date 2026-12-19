"""Define payment diagnosis API response schemas."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.pagination import PaginationMetadata


DiagnosisStatus = Literal[
    "BLOCKED",
    "ACCEPTED",
    "UNCERTAIN",
    "INVALID_INPUT",
    "INFERENCE_FAILED",
    "REQUIRES_VERIFICATION",
]


ConfidenceLevel = Literal[
    "HIGH",
    "MEDIUM",
    "LOW",
]


class PredictionSummary(BaseModel):

    model_config = ConfigDict(
        extra="ignore",
        allow_inf_nan=False,
    )

    id: UUID

    payment_id: str

    diagnosis_status: DiagnosisStatus

    predicted_cause: str | None = None

    confidence: float | None = Field(
        default=None,
        ge=0,
        le=1,
    )

    confidence_level: ConfidenceLevel | None = None

    model_version: str | None = None

    calibration_version: str | None = None

    calibration_method: str | None = None

    block_reasons: list[str]

    recovery_blocked: Literal[True]

    automatic_payment_retry_allowed: Literal[False]

    manual_review_required: Literal[True]

    latency_ms: float = Field(ge=0)

    created_at: datetime

    updated_at: datetime


class PredictionResponse(PredictionSummary):

    explanation: dict[str, Any] | None = None

    class_probabilities: dict[str, float] | None = None

    normalized_entropy: float | None = Field(
        default=None,
        ge=0,
        le=1,
    )

    probability_margin: float | None = Field(
        default=None,
        ge=0,
        le=1,
    )

    input_features: dict[str, Any]

    compatibility: dict[str, Any] | None = None

    explanation_status: Literal[
        "AVAILABLE",
        "UNAVAILABLE",
    ]

    source: Literal[
        "database",
        "redis",
    ]


class PredictionListResponse(BaseModel):

    pagination: PaginationMetadata

    items: list[PredictionSummary]


class FeatureContribution(BaseModel):

    model_config = ConfigDict(
        allow_inf_nan=False,
    )

    feature: str

    display_name: str

    feature_value: Any

    shap_value: float

    absolute_contribution: float = Field(ge=0)

    direction: str

    description: str


class SHAPExplanation(BaseModel):

    model_config = ConfigDict(
        allow_inf_nan=False,
    )

    method: Literal["SHAP"]

    explained_class: str

    output_space: str

    baseline_score: float

    original_model_score: float

    reconstructed_score: float

    additivity_error: float

    top_features: list[FeatureContribution]

    supporting_features: list[FeatureContribution]

    opposing_features: list[FeatureContribution]

    all_feature_contributions: list[FeatureContribution]

    summary: str

    limitation: str


class ExplanationResponse(BaseModel):

    model_config = ConfigDict(
        allow_inf_nan=False,
    )

    prediction_id: UUID

    payment_id: str

    diagnosis_status: DiagnosisStatus

    predicted_cause: str | None = None

    confidence: float | None = Field(
        default=None,
        ge=0,
        le=1,
    )

    explanation_status: Literal[
        "AVAILABLE",
        "UNAVAILABLE",
    ]

    explanation: SHAPExplanation | None = None

    unavailable_reason: str | None = None

    block_reasons: list[str]

    recovery_blocked: Literal[True]

    automatic_payment_retry_allowed: Literal[False]

    manual_review_required: Literal[True]

    source: Literal[
        "database",
        "redis",
    ]


class DiagnosisHealthResponse(BaseModel):

    status: Literal[
        "healthy",
        "degraded",
        "unavailable",
    ]

    database_status: Literal[
        "connected",
        "unavailable",
    ]

    redis_status: Literal[
        "connected",
        "unavailable",
    ]

    rabbitmq_status: Literal[
        "connected",
        "unavailable",
    ]

    diagnosis_queue: str

    diagnosis_queue_available: bool

    diagnosis_worker_consumers: int | None = Field(
        default=None,
        ge=0,
    )

    ml_runtime_status: Literal["NOT_VERIFIED"]

    ml_execution_environment: Literal["Linux"]

    api_ml_artifacts_loaded: Literal[False]

    stored_predictions: int | None = Field(
        default=None,
        ge=0,
    )

    recovery_blocked: Literal[True]

    automatic_payment_retry_allowed: Literal[False]

    manual_review_required: Literal[True]