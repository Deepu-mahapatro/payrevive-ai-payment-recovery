"""Converts Razorpay responses into validated database records."""

from uuid import UUID
from datetime import datetime, timezone
from typing import Any, Literal, TypedDict

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

from app.core.exceptions import RazorpayDataMappingError


class RazorpayOrderData(BaseModel):
    """Validates the order fields required for persistence."""

    model_config = ConfigDict(
        extra="ignore",
        strict=True,
        hide_input_in_errors=True,
    )

    id: str = Field(
        pattern=r"^order_[A-Za-z0-9]+$",
        max_length=100,
    )

    receipt: str | None = Field(
        default=None,
        max_length=100,
    )

    amount: int = Field(
        gt=0,
        le=9223372036854775807,
    )

    amount_paid: int = Field(
        ge=0,
        le=9223372036854775807,
    )

    amount_due: int = Field(
        ge=0,
        le=9223372036854775807,
    )

    currency: Literal["INR"]

    status: Literal[
        "created",
        "attempted",
        "paid",
    ]

    attempts: int = Field(
        ge=0,
        le=2147483647,
    )

    created_at: int = Field(gt=0)

    @model_validator(mode="after")
    def validate_order_amounts(self):

        if self.amount_paid + self.amount_due != self.amount:
            raise ValueError(
                "Order amounts are inconsistent."
            )

        if self.status == "paid":

            if (
                self.amount_paid != self.amount
                or self.amount_due != 0
            ):
                raise ValueError(
                    "Paid order amounts are inconsistent."
                )

        return self


class OrderPersistenceData(TypedDict):
    """Defines the fields accepted by the order repository."""

    razorpay_order_id: str
    receipt: str | None
    amount: int
    amount_paid: int
    amount_due: int
    currency: str
    status: str
    attempts: int
    razorpay_created_at: datetime


def map_razorpay_order(
    raw_order: dict[str, Any],
) -> OrderPersistenceData:
    """Validates and maps a Razorpay order response."""

    try:

        order = RazorpayOrderData.model_validate(
            raw_order
        )

        created_at = datetime.fromtimestamp(
            order.created_at,
            tz=timezone.utc,
        )

        return {
            "razorpay_order_id": order.id,
            "receipt": order.receipt,
            "amount": order.amount,
            "amount_paid": order.amount_paid,
            "amount_due": order.amount_due,
            "currency": order.currency,
            "status": order.status,
            "attempts": order.attempts,
            "razorpay_created_at": created_at,
        }

    except (
        ValidationError,
        ValueError,
        OverflowError,
        OSError,
    ):

        raise RazorpayDataMappingError(
            "Razorpay order response contains invalid data."
        ) from None

class RazorpayCardData(BaseModel):
    """Validates permitted card metadata."""

    model_config = ConfigDict(
        extra="ignore",
        strict=True,
        hide_input_in_errors=True,
    )

    network: str | None = Field(
        default=None,
        max_length=30,
    )

    type: str | None = Field(
        default=None,
        max_length=30,
    )

    issuer: str | None = Field(
        default=None,
        max_length=50,
    )


class RazorpayPaymentData(BaseModel):
    """Validates payment fields required for persistence."""

    model_config = ConfigDict(
        extra="ignore",
        strict=True,
        hide_input_in_errors=True,
    )

    id: str = Field(
        pattern=r"^pay_[A-Za-z0-9]+$",
        max_length=100,
    )

    order_id: str | None = Field(
        default=None,
        pattern=r"^order_[A-Za-z0-9]+$",
        max_length=100,
    )

    amount: int = Field(
        gt=0,
        le=9223372036854775807,
    )

    currency: Literal["INR"]

    status: Literal[
        "created",
        "authorized",
        "captured",
        "failed",
        "refunded",
    ]

    captured: bool

    method: str | None = Field(
        default=None,
        max_length=30,
    )

    bank: str | None = Field(
        default=None,
        max_length=50,
    )

    card: RazorpayCardData | None = None

    international: bool | None = None

    error_code: str | None = Field(
        default=None,
        max_length=100,
    )

    error_description: str | None = None

    error_source: str | None = Field(
        default=None,
        max_length=100,
    )

    error_step: str | None = Field(
        default=None,
        max_length=100,
    )

    error_reason: str | None = Field(
        default=None,
        max_length=100,
    )

    created_at: int = Field(gt=0)

    @model_validator(mode="after")
    def validate_payment_status(self):

        if self.status in {"captured", "refunded"}:

            if not self.captured:
                raise ValueError(
                    "Captured or refunded payment must "
                    "have captured=True."
                )

        if self.status in {
            "created",
            "authorized",
            "failed",
        }:

            if self.captured:
                raise ValueError(
                    "Uncaptured payment has an invalid "
                    "captured flag."
                )

        return self


class PaymentPersistenceData(TypedDict):
    """Defines fields accepted by the payment repository."""

    razorpay_payment_id: str
    order_id: UUID | None
    amount: int
    currency: str
    status: str
    captured: bool
    method: str | None
    bank: str | None
    card_network: str | None
    card_type: str | None
    card_issuer: str | None
    international: bool | None
    error_code: str | None
    error_description: str | None
    error_source: str | None
    error_step: str | None
    error_reason: str | None
    razorpay_created_at: datetime


def map_razorpay_payment(
    raw_payment: dict[str, Any],
    order_id: UUID | None = None,
) -> PaymentPersistenceData:
    """Converts a Razorpay payment into database fields."""

    try:

        payment = RazorpayPaymentData.model_validate(
            raw_payment
        )

        created_at = datetime.fromtimestamp(
            payment.created_at,
            tz=timezone.utc,
        )

        card = payment.card

        return {
            "razorpay_payment_id": payment.id,
            "order_id": order_id,
            "amount": payment.amount,
            "currency": payment.currency,
            "status": payment.status,
            "captured": payment.captured,
            "method": payment.method,
            "bank": payment.bank,

            "card_network": (
                card.network if card else None
            ),

            "card_type": (
                card.type if card else None
            ),

            "card_issuer": (
                card.issuer if card else None
            ),

            "international": payment.international,

            "error_code": payment.error_code,

            "error_description": (
                payment.error_description
            ),

            "error_source": payment.error_source,
            "error_step": payment.error_step,
            "error_reason": payment.error_reason,

            "razorpay_created_at": created_at,
        }

    except (
        ValidationError,
        ValueError,
        OverflowError,
        OSError,
    ):

        raise RazorpayDataMappingError(
            "Razorpay payment response contains invalid data."
        ) from None