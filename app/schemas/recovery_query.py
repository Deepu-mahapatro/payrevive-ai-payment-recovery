"""Define read-only recovery decision API schemas."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.pagination import PaginationMetadata

from app.schemas.recovery_decision import (
    RecoveryDecisionResponse,
    RecoveryDecisionExplanation,
)


DecisionStatus = Literal[
    "RECOVERY_RECOMMENDED",
    "MANUAL_REVIEW_REQUIRED",
    "STOP_RETRY",
    "DECISION_FAILED",
]

EligibilityStatus = Literal[
    "ELIGIBLE",
    "BLOCKED",
    "TERMINAL",
]

DataSource = Literal[
    "database",
    "redis",
]


class RecoverySafetyResponse(BaseModel):

    model_config = ConfigDict(
        extra="ignore",
        allow_inf_nan=False,
    )

    simulation_only: Literal[True]
    recovery_blocked: Literal[True]
    execution_authorized: Literal[False]
    automatic_payment_retry_allowed: Literal[False]
    manual_review_required: Literal[True]
    learning_allowed: Literal[False]
    feedback_expected: Literal[False]
    deployment_status: Literal["NOT_APPROVED"]


class RecoveryDecisionSummary(RecoverySafetyResponse):

    decision_id: UUID

    payment_id: str

    order_id: str | None = None

    prediction_id: UUID | None = None

    decision_source: Literal["DATABASE"]

    decision_status: DecisionStatus

    eligibility_status: EligibilityStatus

    selected_action: str

    selection_method: str

    predicted_cause: str | None = None

    diagnosis_status: str | None = None

    diagnosis_confidence: float | None = Field(
        default=None,
        ge=0,
        le=1,
    )

    payment_amount_paise: int = Field(gt=0)

    outstanding_amount_paise: int | None = Field(
        default=None,
        ge=0,
    )

    currency: str

    latency_ms: float = Field(ge=0)

    created_at: datetime

    updated_at: datetime


class StoredRecoveryDecisionResponse(
    RecoveryDecisionResponse
):

    decision_source: Literal["DATABASE"]

    internal_payment_id: UUID

    updated_at: datetime

    source: DataSource


class RecoveryDecisionListResponse(BaseModel):

    source: Literal["database"]

    pagination: PaginationMetadata

    items: list[RecoveryDecisionSummary]


class RecoveryExplanationResponse(
    RecoverySafetyResponse
):

    decision_id: UUID

    payment_id: str

    prediction_id: UUID | None = None

    decision_status: DecisionStatus

    eligibility_status: EligibilityStatus

    selected_action: str

    selection_method: str

    eligible_actions: list[str]

    excluded_actions: dict[str, list[str]]

    explanation: RecoveryDecisionExplanation

    created_at: datetime

    source: DataSource


class RecoveryHealthResponse(
    RecoverySafetyResponse
):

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

    recovery_queue: str

    recovery_queue_available: bool

    recovery_worker_consumers: int | None = Field(
        default=None,
        ge=0,
    )

    queued_messages: int | None = Field(
        default=None,
        ge=0,
    )

    stored_decisions: int | None = Field(
        default=None,
        ge=0,
    )

    recovery_runtime_status: Literal["NOT_VERIFIED"]

    recovery_execution_environment: Literal["Linux"]

    api_recovery_artifacts_loaded: Literal[False]