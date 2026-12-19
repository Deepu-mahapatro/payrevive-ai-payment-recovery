"""Extract live payment and order feature information."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.payment import Payment
from app.db.models.order import Order


class PaymentFeatureExtractionError(ValueError):
    """Represent invalid payment feature information."""


@dataclass(frozen=True, slots=True)
class PaymentFeatureContext:

    payment_id: str
    order_id: UUID | None
    razorpay_order_id: str | None

    amount: int
    currency: str
    payment_method: str | None
    payment_status: str

    bank: str | None
    card_network: str | None
    card_type: str | None
    card_issuer: str | None

    error_code: str | None
    error_source: str | None
    error_step: str | None
    error_reason: str | None

    payment_created_at: datetime

    order_amount: int | None
    order_amount_paid: int | None
    order_amount_due: int | None
    order_status: str | None
    order_attempts: int | None
    order_created_at: datetime | None

    @property
    def amount_in_rupees(self) -> float:

        if self.currency != "INR":
            raise PaymentFeatureExtractionError(
                "Unsupported payment currency"
            )

        return self.amount / 100

    def get_payment_features(self) -> dict[str, Any]:

        return {
            "error_source": self.error_source,
            "error_step": self.error_step,
            "error_reason": self.error_reason,
            "payment_method": self.payment_method,
            "amount_bucket": None,
        }

    def get_missing_payment_features(
        self,
    ) -> tuple[str, ...]:

        return tuple(
            name
            for name, value in
            self.get_payment_features().items()
            if value is None
            or not isinstance(value, str)
            or not value.strip()
        )

    def get_unavailable_feature_reasons(
        self,
    ) -> dict[str, str]:

        reasons = {}

        for name in self.get_missing_payment_features():

            if name == "amount_bucket":

                reasons[name] = (
                    "TRAINING_AMOUNT_BUCKET_THRESHOLDS_UNAVAILABLE"
                )

            else:

                reasons[name] = (
                    "PAYMENT_FEATURE_VALUE_UNAVAILABLE"
                )

        return reasons


def build_payment_context(
    payment: Payment,
    order: Order | None = None,
) -> PaymentFeatureContext:

    if payment.status != "failed":
        raise PaymentFeatureExtractionError(
            "Payment must have failed status"
        )

    if (
        isinstance(payment.amount, bool)
        or not isinstance(payment.amount, int)
        or payment.amount <= 0
    ):
        raise PaymentFeatureExtractionError(
            "Invalid payment amount"
        )

    if payment.currency != "INR":
        raise PaymentFeatureExtractionError(
            "Unsupported payment currency"
        )

    if (
        not isinstance(
            payment.razorpay_created_at,
            datetime,
        )
        or payment.razorpay_created_at.utcoffset()
        is None
    ):
        raise PaymentFeatureExtractionError(
            "Payment timestamp must be timezone-aware"
        )

    if payment.order_id is not None and order is None:
        raise PaymentFeatureExtractionError(
            "Associated order record is missing"
        )

    if order is not None:

        if payment.order_id != order.id:
            raise PaymentFeatureExtractionError(
                "Payment and order identifiers mismatch"
            )

        if payment.currency != order.currency:
            raise PaymentFeatureExtractionError(
                "Payment and order currencies mismatch"
            )

    return PaymentFeatureContext(
        payment_id=payment.razorpay_payment_id,
        order_id=payment.order_id,

        razorpay_order_id=(
            order.razorpay_order_id
            if order is not None
            else None
        ),

        amount=payment.amount,
        currency=payment.currency,
        payment_method=payment.method,
        payment_status=payment.status,

        bank=payment.bank,
        card_network=payment.card_network,
        card_type=payment.card_type,
        card_issuer=payment.card_issuer,

        error_code=payment.error_code,
        error_source=payment.error_source,
        error_step=payment.error_step,
        error_reason=payment.error_reason,

        payment_created_at=(
            payment.razorpay_created_at
        ),

        order_amount=(
            order.amount
            if order is not None
            else None
        ),

        order_amount_paid=(
            order.amount_paid
            if order is not None
            else None
        ),

        order_amount_due=(
            order.amount_due
            if order is not None
            else None
        ),

        order_status=(
            order.status
            if order is not None
            else None
        ),

        order_attempts=(
            order.attempts
            if order is not None
            else None
        ),

        order_created_at=(
            order.razorpay_created_at
            if order is not None
            else None
        ),
    )


async def extract_payment_context(
    session: AsyncSession,
    *,
    payment_id: str,
) -> PaymentFeatureContext:

    if (
        not isinstance(payment_id, str)
        or not payment_id.startswith("pay_")
        or len(payment_id) <= 4
        or len(payment_id) > 100
    ):
        raise PaymentFeatureExtractionError(
            "Invalid payment identifier"
        )

    statement = (
        select(Payment, Order)
        .outerjoin(
            Order,
            Payment.order_id == Order.id,
        )
        .where(
            Payment.razorpay_payment_id
            == payment_id
        )
    )

    result = await session.execute(
        statement
    )

    record = result.one_or_none()

    if record is None:
        raise LookupError(
            "Payment record not found"
        )

    payment, order = record

    return build_payment_context(
        payment,
        order,
    )