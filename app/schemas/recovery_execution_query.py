"""Define recovery execution API contracts."""

from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)

from app.schemas.recovery_execution import ExecutionAction

from app.schemas.recovery_execution_result import (
    RecoveryExecutionResult,
)


class RecoveryExecutionListResponse(BaseModel):

    model_config = ConfigDict(extra="forbid")

    items: list[RecoveryExecutionResult]

    total: int = Field(ge=0)

    limit: int = Field(ge=1, le=100)

    offset: int = Field(ge=0)

    has_more: bool


class RecoveryExecutionHealthResponse(BaseModel):

    model_config = ConfigDict(extra="forbid")

    service: Literal[
        "recovery_execution"
    ] = "recovery_execution"

    status: Literal[
        "healthy",
        "degraded",
        "unavailable",
    ]

    database_available: bool

    redis_available: bool

    rabbitmq_available: bool

    execution_queue_available: bool

    execution_queue_consumers: int = Field(ge=0)

    execution_mode: Literal[
        "SIMULATION_ONLY"
    ] = "SIMULATION_ONLY"

    simulation_only: Literal[True] = True

    execution_authorized: Literal[False] = False

    automatic_payment_retry_allowed: Literal[False] = False

    deployment_status: Literal[
        "NOT_APPROVED"
    ] = "NOT_APPROVED"


class RecoveryExecutionSimulationBody(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        hide_input_in_errors=True,
    )

    decision_id: UUID

    payment_id: str = Field(
        pattern=r"^pay_controlled_[A-Za-z0-9_-]{1,80}$"
    )

    order_id: str = Field(
        pattern=r"^order_controlled_[A-Za-z0-9_-]{1,80}$"
    )

    selected_action: ExecutionAction

    outstanding_amount_paise: int = Field(
        ge=0,
        le=10000000,
        strict=True,
    )

    currency: Literal["INR"] = "INR"

    minimum_delay_minutes: int | None = Field(
        default=None,
        ge=0,
        le=1440,
        strict=True,
    )

    simulation_only: Literal[True] = True