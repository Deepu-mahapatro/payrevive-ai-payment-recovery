"""Define recovery execution eligibility schemas."""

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


class ExecutionEligibilityRequest(BaseModel):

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


class ExecutionEligibilitySnapshot(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        hide_input_in_errors=True,
        allow_inf_nan=False,
    )

    decision_id: UUID

    payment_id: str

    internal_payment_id: UUID

    decision_payment_id: UUID

    order_id: str | None = None

    prediction_id: UUID | None = None

    decision_prediction_id: UUID | None = None

    prediction_payment_id: UUID | None = None

    payment_status: Literal[
        "created",
        "authorized",
        "captured",
        "failed",
        "refunded",
    ]

    payment_captured: bool

    order_status: Literal[
        "created",
        "attempted",
        "paid",
    ] | None = None

    payment_amount_paise: int = Field(gt=0)

    decision_amount_paise: int = Field(gt=0)

    order_amount_paise: int | None = Field(
        default=None,
        gt=0,
    )

    outstanding_amount_paise: int | None = Field(
        default=None,
        ge=0,
    )

    decision_outstanding_amount_paise: int | None = Field(
        default=None,
        ge=0,
    )

    currency: str = Field(
        pattern=r"^[A-Z]{3}$",
    )

    decision_currency: str

    order_currency: str | None = None

    order_attempts: int | None = Field(
        default=None,
        ge=0,
    )

    diagnosis_status: str | None = None

    diagnosis_confidence: float | None = Field(
        default=None,
        ge=0,
        le=1,
    )

    predicted_cause: str | None = None

    model_version: str | None = None

    decision_diagnosis_status: str | None = None

    decision_diagnosis_confidence: float | None = Field(
        default=None,
        ge=0,
        le=1,
    )

    decision_predicted_cause: str | None = None

    decision_model_version: str | None = None

    decision_source: str

    decision_status: str

    eligibility_status: str

    selection_method: str

    selected_action: ExecutionAction

    eligible_actions: tuple[ExecutionAction, ...]

    minimum_delay_minutes: int | None = Field(
        default=None,
        ge=0,
    )

    simulation_only: bool

    recovery_blocked: bool

    execution_authorized: bool

    automatic_payment_retry_allowed: bool

    manual_review_required: bool

    learning_allowed: bool

    feedback_expected: bool

    deployment_status: str

    decision_created_at: datetime

    @model_validator(mode="after")
    def validate_snapshot(self):

        if self.decision_created_at.utcoffset() is None:
            raise ValueError(
                "Decision timestamp must be timezone-aware."
            )

        return self


class ExecutionEligibilityResult(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        hide_input_in_errors=True,
    )

    decision_id: UUID

    payment_id: str

    order_id: str | None

    prediction_id: UUID | None

    payment_status: str

    order_status: str | None

    diagnosis_status: str | None

    decision_status: str

    selected_action: ExecutionAction

    effective_action: Literal[
        "MANUAL_REVIEW",
        "STOP_RETRY",
    ]

    eligibility_status: Literal[
        "TERMINAL",
        "BLOCKED",
    ]

    outstanding_amount_paise: int | None = Field(
        ge=0,
    )

    currency: str

    order_attempts: int | None

    retry_limit: int = Field(gt=0)

    retry_limit_reached: bool

    decision_compatible: bool

    diagnosis_compatible: bool

    requires_retry_authorization: bool

    requires_customer_interaction: bool

    requires_gateway_operation: bool

    minimum_delay_minutes: int = Field(ge=0)

    block_reasons: tuple[str, ...]

    internal_plan_allowed: Literal[True] = True

    simulation_only: Literal[True] = True

    recovery_blocked: Literal[True] = True

    execution_authorized: Literal[False] = False

    external_execution_allowed: Literal[False] = False

    gateway_operation_allowed: Literal[False] = False

    customer_contact_allowed: Literal[False] = False

    automatic_payment_retry_allowed: Literal[False] = False

    manual_review_required: Literal[True] = True

    learning_allowed: Literal[False] = False

    feedback_expected: Literal[False] = False

    deployment_status: Literal["NOT_APPROVED"] = (
        "NOT_APPROVED"
    )

    checked_at: datetime

    @model_validator(mode="after")
    def validate_result(self):

        expected_action = (
            "STOP_RETRY"
            if self.eligibility_status == "TERMINAL"
            else "MANUAL_REVIEW"
        )

        if self.effective_action != expected_action:
            raise ValueError(
                "Invalid effective safety action."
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

        if self.checked_at.utcoffset() is None:
            raise ValueError(
                "Eligibility timestamp must be timezone-aware."
            )

        return self