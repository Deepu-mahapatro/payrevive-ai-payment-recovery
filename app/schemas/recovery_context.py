"""Define recovery context and eligibility schemas."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class RecoveryOperationalContext(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        frozen=True,
        allow_inf_nan=False,
    )

    attempt_number: int | None = Field(
        default=None,
        ge=1,
    )

    previous_attempt_resolved: bool = False

    retry_authorized: bool = False

    gateway_retry_allowed: bool = False

    bank_available: bool = False

    customer_contact_allowed: bool = False


class RecoveryPaymentContext(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        frozen=True,
        allow_inf_nan=False,
    )

    predicted_cause: str

    payment_method: str

    amount: float = Field(gt=0)

    bank_success_rate_1h: float = Field(
        ge=0,
        le=1,
    )

    customer_success_rate_30d: float = Field(
        ge=0,
        le=1,
    )

    attempt_number: int = Field(ge=1)


class RecoveryEligibilityResult(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        allow_inf_nan=False,
    )

    payment_id: str

    order_id: str | None = None

    prediction_id: str | None = None

    payment_status: str

    order_status: str | None = None

    diagnosis_status: str | None = None

    currency: str

    payment_amount_paise: int

    outstanding_amount_paise: int | None = None

    order_attempts: int | None = None

    recovery_attempt_number: int | None = None

    eligibility_status: Literal[
        "ELIGIBLE",
        "BLOCKED",
        "TERMINAL",
    ]

    policy_evaluation_allowed: bool = False

    block_reasons: list[str] = Field(
        default_factory=list
    )

    eligible_actions: list[str] = Field(
        default_factory=list
    )

    excluded_actions: dict[str, list[str]] = Field(
        default_factory=dict
    )

    safety_routing_status: str | None = None

    diagnosis_payload: dict[str, Any] | None = None

    payment_context: RecoveryPaymentContext | None = None

    operational_context: dict[str, Any] | None = None

    context: dict[str, Any] | None = None

    context_key: str | None = None

    simulation_only: Literal[True] = True

    recovery_blocked: Literal[True] = True

    execution_authorized: Literal[False] = False

    automatic_payment_retry_allowed: Literal[False] = False

    manual_review_required: Literal[True] = True

    deployment_status: Literal[
        "NOT_APPROVED"
    ] = "NOT_APPROVED"
