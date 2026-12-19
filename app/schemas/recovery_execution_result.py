"""Define protected recovery execution results."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from app.schemas.recovery_execution import (
    ExecutionAction,
)

from app.schemas.execution_eligibility import (
    ExecutionEligibilityResult,
)

from app.schemas.recovery_payment_link import (
    RecoveryPaymentLinkResult,
)


class RecoveryExecutionRequest(BaseModel):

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


class RecoveryExecutionSimulationRequest(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        hide_input_in_errors=True,
    )

    decision_id: UUID

    payment_id: str = Field(
        pattern=r"^pay_controlled_[A-Za-z0-9_-]{1,80}$",
    )

    order_id: str = Field(
        pattern=r"^order_controlled_[A-Za-z0-9_-]{1,80}$",
    )

    selected_action: ExecutionAction

    outstanding_amount_paise: int = Field(
        ge=0,
        le=10000000,
    )

    currency: Literal["INR"] = "INR"

    minimum_delay_minutes: int | None = Field(
        default=None,
        ge=0,
        le=1440,
    )

    simulation_only: Literal[True] = True

    @model_validator(mode="after")
    def validate_amount(self):

        if self.selected_action == "STOP_RETRY":

            if self.outstanding_amount_paise != 0:

                raise ValueError(
                    "Controlled stop fixture requires zero balance."
                )

        elif self.outstanding_amount_paise < 100:

            raise ValueError(
                "Controlled recovery requires at least 100 paise."
            )

        return self


class RecoveryExecutionResult(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        hide_input_in_errors=True,
        allow_inf_nan=False,
    )

    execution_id: UUID

    decision_id: UUID

    payment_id: str

    order_id: str | None

    execution_source: Literal[
        "DATABASE",
        "CONTROLLED_SIMULATION",
    ]

    execution_status: Literal[
        "SIMULATED",
        "BLOCKED",
        "MANUAL_REVIEW_REQUIRED",
        "STOPPED",
    ]

    selected_action: ExecutionAction

    effective_action: ExecutionAction

    outstanding_amount_paise: int | None = Field(
        ge=0,
    )

    currency: str

    operation: str

    minimum_delay_minutes: int = Field(
        ge=0,
    )

    earliest_execution_at: datetime | None = None

    eligibility: ExecutionEligibilityResult | None = None

    payment_link: RecoveryPaymentLinkResult | None = None

    plan_id: UUID | None = None

    block_reasons: tuple[str, ...]

    message: str

    execution_mode: Literal[
        "SIMULATION_ONLY"
    ] = "SIMULATION_ONLY"

    simulation_only: Literal[True] = True

    recovery_blocked: Literal[True] = True

    execution_authorized: Literal[False] = False

    execution_performed: Literal[False] = False

    gateway_called: Literal[False] = False

    customer_contacted: Literal[False] = False

    payment_link_created: Literal[False] = False

    automatic_payment_retry_allowed: Literal[False] = False

    manual_review_required: Literal[True] = True

    learning_allowed: Literal[False] = False

    feedback_expected: Literal[False] = False

    deployment_status: Literal[
        "NOT_APPROVED"
    ] = "NOT_APPROVED"

    latency_ms: float = Field(
        ge=0,
    )

    created_at: datetime

    @model_validator(mode="after")
    def validate_execution_result(self):

        if self.created_at.utcoffset() is None:

            raise ValueError(
                "Execution timestamp must be timezone-aware."
            )

        if self.earliest_execution_at is not None:

            if self.earliest_execution_at.utcoffset() is None:

                raise ValueError(
                    "Execution schedule must be timezone-aware."
                )

        if not self.block_reasons:

            raise ValueError(
                "Execution block reasons are required."
            )

        if len(set(self.block_reasons)) != len(
            self.block_reasons
        ):

            raise ValueError(
                "Duplicate execution block reasons."
            )

        if self.execution_source == "DATABASE":

            if self.eligibility is None:

                raise ValueError(
                    "Database eligibility is required."
                )

            if self.execution_status not in {
                "BLOCKED",
                "STOPPED",
            }:

                raise ValueError(
                    "Database execution must remain blocked."
                )

            if self.eligibility.decision_id != self.decision_id:

                raise ValueError(
                    "Eligibility decision mismatch."
                )

            if self.eligibility.payment_id != self.payment_id:

                raise ValueError(
                    "Eligibility payment mismatch."
                )

            if self.eligibility.effective_action != self.effective_action:

                raise ValueError(
                    "Eligibility action mismatch."
                )

            if self.payment_link is not None:

                if self.payment_link.status == "SIMULATED":

                    raise ValueError(
                        "Database recovery cannot simulate a payable link."
                    )

        else:

            if self.eligibility is not None:

                raise ValueError(
                    "Controlled simulation cannot contain database eligibility."
                )

            if self.execution_status == "BLOCKED":

                raise ValueError(
                    "Invalid controlled simulation status."
                )

        if self.execution_status == "STOPPED":

            if self.effective_action != "STOP_RETRY":

                raise ValueError(
                    "Stopped execution requires STOP_RETRY."
                )

            if self.earliest_execution_at is not None:

                raise ValueError(
                    "Stopped execution cannot be scheduled."
                )

        if self.payment_link is not None:

            if (
                self.payment_link.decision_id != self.decision_id
                or self.payment_link.payment_id != self.payment_id
                or self.payment_link.order_id != self.order_id
                or self.payment_link.currency != self.currency
                or self.payment_link.outstanding_amount_paise
                != self.outstanding_amount_paise
            ):

                raise ValueError(
                    "Payment link execution identity mismatch."
                )

        return self