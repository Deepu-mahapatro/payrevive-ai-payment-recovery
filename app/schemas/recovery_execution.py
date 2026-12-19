"""Define validated recovery execution planning schemas."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)


ExecutionAction = Literal[
    "IMMEDIATE_RETRY",
    "DELAYED_RETRY",
    "REQUEST_REAUTHENTICATION",
    "REQUEST_CORRECTION",
    "NOTIFY_CUSTOMER",
    "ESCALATE_MERCHANT",
    "MANUAL_REVIEW",
    "STOP_RETRY",
]


ExecutionPlanningStatus = Literal[
    "SIMULATED",
    "MANUAL_REVIEW_REQUIRED",
    "STOPPED",
]


class RecoveryExecutionPlanRequest(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        hide_input_in_errors=True,
    )

    decision_id: UUID

    payment_id: str = Field(
        pattern=r"^pay_[A-Za-z0-9_-]{1,96}$",
        max_length=100,
    )

    order_id: str | None = Field(
        default=None,
        pattern=r"^order_[A-Za-z0-9_-]{1,94}$",
        max_length=100,
    )

    selected_action: ExecutionAction

    outstanding_amount_paise: int | None = Field(
        default=None,
        ge=0,
        le=9223372036854775807,
    )

    currency: Literal["INR"]

    minimum_delay_minutes: int | None = Field(
        default=None,
        ge=0,
        le=525600,
    )

    simulation_only: Literal[True] = True

    execution_authorized: Literal[False] = False

    automatic_payment_retry_allowed: Literal[False] = False


class RecoveryExecutionPlan(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        hide_input_in_errors=True,
    )

    plan_id: UUID

    decision_id: UUID

    payment_id: str

    order_id: str | None

    selected_action: ExecutionAction

    operation: str

    planning_status: ExecutionPlanningStatus

    outstanding_amount_paise: int | None = Field(
        ge=0,
    )

    currency: Literal["INR"]

    requires_retry_authorization: bool

    requires_customer_interaction: bool

    requires_gateway_operation: bool

    minimum_delay_minutes: int = Field(
        ge=0,
    )

    earliest_execution_at: datetime | None = None

    message: str

    configuration_version: str

    execution_mode: Literal["SIMULATION_ONLY"] = (
        "SIMULATION_ONLY"
    )

    simulation_only: Literal[True] = True

    recovery_blocked: Literal[True] = True

    execution_authorized: Literal[False] = False

    execution_performed: Literal[False] = False

    gateway_called: Literal[False] = False

    customer_contacted: Literal[False] = False

    automatic_payment_retry_allowed: Literal[False] = False

    manual_review_required: Literal[True] = True

    learning_allowed: Literal[False] = False

    feedback_expected: Literal[False] = False

    deployment_status: Literal["NOT_APPROVED"] = (
        "NOT_APPROVED"
    )

    created_at: datetime

    @model_validator(mode="after")
    def validate_plan(self):

        if self.created_at.utcoffset() is None:
            raise ValueError(
                "Creation timestamp must be timezone-aware."
            )

        if self.earliest_execution_at is not None:

            if (
                self.earliest_execution_at.utcoffset()
                is None
            ):
                raise ValueError(
                    "Execution timestamp must be timezone-aware."
                )

            if (
                self.earliest_execution_at
                < self.created_at
            ):
                raise ValueError(
                    "Invalid execution timestamp."
                )

        if self.selected_action == "STOP_RETRY":

            if self.planning_status != "STOPPED":
                raise ValueError(
                    "Stop action requires stopped status."
                )

        elif self.selected_action == "MANUAL_REVIEW":

            if (
                self.planning_status
                != "MANUAL_REVIEW_REQUIRED"
            ):
                raise ValueError(
                    "Manual review status is required."
                )

        elif self.planning_status != "SIMULATED":

            raise ValueError(
                "Invalid simulation planning status."
            )

        if self.selected_action == "DELAYED_RETRY":

            if self.earliest_execution_at is None:
                raise ValueError(
                    "Delayed recovery timestamp is required."
                )

            delay_seconds = (
                self.earliest_execution_at
                - self.created_at
            ).total_seconds()

            if (
                delay_seconds
                < self.minimum_delay_minutes * 60
            ):
                raise ValueError(
                    "Minimum execution delay not satisfied."
                )

        elif self.earliest_execution_at is not None:

            raise ValueError(
                "Unexpected execution timestamp."
            )

        return self