"""Define protected recovery payment link schemas."""

from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)


class RecoveryPaymentLinkRequest(BaseModel):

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


class PaymentLinkSimulationRequest(BaseModel):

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

    order_id: str = Field(
        pattern=r"^order_[A-Za-z0-9_-]{1,94}$",
        max_length=100,
    )

    amount_paise: int = Field(
        ge=100,
        le=10000000,
    )

    currency: Literal["INR"] = "INR"

    selected_action: Literal[
        "IMMEDIATE_RETRY",
        "DELAYED_RETRY",
        "REQUEST_REAUTHENTICATION",
        "REQUEST_CORRECTION",
    ]

    simulation_only: Literal[True] = True


class PaymentLinkNotification(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
    )

    sms: Literal[False] = False

    email: Literal[False] = False


class PaymentLinkNotes(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
    )

    recovery_decision_id: str

    original_payment_id: str

    original_order_id: str


class RazorpayPaymentLinkPayload(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
    )

    amount: int = Field(
        ge=100,
        le=10000000,
    )

    currency: Literal["INR"] = "INR"

    accept_partial: Literal[False] = False

    reference_id: str = Field(
        pattern=r"^rec_[a-f0-9]{32}$",
        max_length=40,
    )

    description: Literal[
        "Payment recovery"
    ] = "Payment recovery"

    notify: PaymentLinkNotification = Field(
        default_factory=PaymentLinkNotification,
    )

    reminder_enable: Literal[False] = False

    notes: PaymentLinkNotes


class SimulatedPaymentLinkResponse(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
    )

    id: str = Field(
        pattern=r"^plink_sim_[a-f0-9]{32}$",
    )

    reference_id: str = Field(
        pattern=r"^rec_[a-f0-9]{32}$",
    )

    amount: int = Field(
        ge=100,
        le=10000000,
    )

    currency: Literal["INR"]

    status: Literal["created"]

    amount_paid: Literal[0] = 0

    short_url: None = None


class RecoveryPaymentLinkResult(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
    )

    decision_id: UUID

    payment_id: str

    order_id: str | None

    outstanding_amount_paise: int | None = Field(
        ge=0,
    )

    currency: str

    selected_action: str

    effective_action: str

    status: Literal[
        "SIMULATED",
        "BLOCKED",
        "STOPPED",
    ]

    reference_id: str | None = None

    simulated_link_id: str | None = None

    payment_link_id: None = None

    payment_link_url: None = None

    request_payload: (
        RazorpayPaymentLinkPayload | None
    ) = None

    block_reasons: tuple[str, ...] = ()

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

    @model_validator(mode="after")
    def validate_result(self):

        if self.status == "SIMULATED":

            if (
                self.reference_id is None
                or self.simulated_link_id is None
                or self.request_payload is None
            ):

                raise ValueError(
                    "Simulation metadata is required."
                )

            if (
                self.request_payload.reference_id
                != self.reference_id
            ):

                raise ValueError(
                    "Recovery reference mismatch."
                )

            if (
                self.request_payload.amount
                != self.outstanding_amount_paise
            ):

                raise ValueError(
                    "Recovery amount mismatch."
                )

        else:

            if any(
                value is not None
                for value in (
                    self.reference_id,
                    self.simulated_link_id,
                    self.request_payload,
                )
            ):

                raise ValueError(
                    "Blocked recovery cannot prepare a link."
                )

            if not self.block_reasons:

                raise ValueError(
                    "Recovery block reasons are required."
                )

        return self