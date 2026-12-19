"""Response schemas for protected recovery feedback queries."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.recovery_outcome import RecoveryOutcomeResult
from app.schemas.recovery_outcome_tracking import (
    RecoveryPaymentObservation,
)
from app.schemas.recovery_reward import RecoveryRewardResult


class RecoveryFeedbackData(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
    )

    outcome: RecoveryOutcomeResult

    observation: RecoveryPaymentObservation

    feedback: RecoveryRewardResult


class RecoveryFeedbackResponse(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
    )

    source: Literal["database", "redis"]

    data: RecoveryFeedbackData


class RecoveryFeedbackListResponse(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
    )

    items: list[RecoveryFeedbackData]

    total: int = Field(ge=0)

    limit: int = Field(ge=1, le=100)

    offset: int = Field(ge=0)

    has_more: bool


class RecoveryFeedbackHealthResponse(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
    )

    service: Literal[
        "recovery_feedback"
    ] = "recovery_feedback"

    status: Literal[
        "healthy",
        "degraded",
        "unavailable",
    ]

    database_available: bool

    redis_available: bool

    rabbitmq_available: bool

    feedback_queue_available: bool

    feedback_queue_consumers: int = Field(ge=0)

    simulation_only: Literal[True] = True

    execution_authorized: Literal[False] = False

    learning_allowed: Literal[False] = False

    live_learning_enabled: Literal[False] = False

    posterior_updates_enabled: Literal[False] = False

    learning_mode: Literal["DISABLED"] = "DISABLED"

    deployment_status: Literal[
        "NOT_APPROVED"
    ] = "NOT_APPROVED"