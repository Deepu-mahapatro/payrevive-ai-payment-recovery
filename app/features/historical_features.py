"""Extract historical payment features from PostgreSQL."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.payment import Payment

from app.features.payment_features import (
    PaymentFeatureContext,
)


BANK_HISTORY_WINDOW = timedelta(hours=1)

METHOD_HISTORY_WINDOW = timedelta(hours=1)

CUSTOMER_SUCCESS_WINDOW = timedelta(days=30)

CUSTOMER_FAILURE_WINDOW = timedelta(days=7)


# Provisional historical payment outcome definitions.
SUCCESSFUL_PAYMENT_STATUS = "captured"

FAILED_PAYMENT_STATUS = "failed"

TERMINAL_PAYMENT_STATUSES = (
    SUCCESSFUL_PAYMENT_STATUS,
    FAILED_PAYMENT_STATUS,
)

# Enable only after confirming training feature semantics.
HISTORICAL_FEATURE_CONTRACT_CONFIRMED = False


class HistoricalFeatureExtractionError(ValueError):
    """Represent invalid historical feature information."""


@dataclass(frozen=True, slots=True)
class HistoricalPaymentStatistics:

    successful_payments: int

    failed_payments: int

    def __post_init__(self) -> None:

        for value in (
            self.successful_payments,
            self.failed_payments,
        ):

            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or value < 0
            ):

                raise HistoricalFeatureExtractionError(
                    "Invalid historical payment count"
                )

    @property
    def total_payments(self) -> int:

        return (
            self.successful_payments
            + self.failed_payments
        )

    @property
    def success_rate(self) -> float | None:

        if self.total_payments == 0:
            return None

        return (
            self.successful_payments
            / self.total_payments
        )


@dataclass(frozen=True, slots=True)
class HistoricalFeatureResult:

    bank_statistics: HistoricalPaymentStatistics | None

    method_statistics: HistoricalPaymentStatistics | None

    bank_success_rate_1h: float | None

    bank_failure_count_1h: int | None

    method_success_rate_1h: float | None

    customer_success_rate_30d: float | None

    customer_failure_count_7d: int | None

    unavailable_reasons: tuple[tuple[str, str], ...]

    reference_time: datetime

    def get_historical_features(self) -> dict[str, Any]:

        return {
            "bank_success_rate_1h":
                self.bank_success_rate_1h,

            "bank_failure_count_1h":
                self.bank_failure_count_1h,

            "method_success_rate_1h":
                self.method_success_rate_1h,

            "customer_success_rate_30d":
                self.customer_success_rate_30d,

            "customer_failure_count_7d":
                self.customer_failure_count_7d,
        }

    def get_missing_historical_features(
        self,
    ) -> tuple[str, ...]:

        return tuple(
            name
            for name, value in
            self.get_historical_features().items()
            if value is None
        )

    def get_unavailable_feature_reasons(
        self,
    ) -> dict[str, str]:

        return dict(self.unavailable_reasons)

    def get_observed_statistics(self) -> dict[str, Any]:

        def serialize(
            statistics: HistoricalPaymentStatistics | None,
        ) -> dict[str, Any] | None:

            if statistics is None:
                return None

            return {
                "successful_payments":
                    statistics.successful_payments,

                "failed_payments":
                    statistics.failed_payments,

                "total_payments":
                    statistics.total_payments,

                "observed_success_rate":
                    statistics.success_rate,
            }

        return {
            "bank": serialize(
                self.bank_statistics
            ),

            "method": serialize(
                self.method_statistics
            ),
        }


def validate_reference_time(
    reference_time: datetime,
) -> None:

    if (
        not isinstance(reference_time, datetime)
        or reference_time.utcoffset() is None
    ):

        raise HistoricalFeatureExtractionError(
            "Reference time must be timezone-aware"
        )


def is_valid_identifier(
    value: str | None,
) -> bool:

    return (
        isinstance(value, str)
        and bool(value.strip())
    )


async def query_payment_statistics(
    session: AsyncSession,
    *,
    context: PaymentFeatureContext,
    window: timedelta,
    bank: str | None = None,
    payment_method: str | None = None,
) -> HistoricalPaymentStatistics:

    reference_time = context.payment_created_at

    validate_reference_time(reference_time)

    if (
        not isinstance(window, timedelta)
        or window <= timedelta(0)
    ):

        raise HistoricalFeatureExtractionError(
            "Historical window must be positive"
        )

    if (bank is None) == (payment_method is None):

        raise HistoricalFeatureExtractionError(
            "Provide exactly one historical filter"
        )

    if bank is not None and not is_valid_identifier(bank):

        raise HistoricalFeatureExtractionError(
            "Invalid bank identifier"
        )

    if (
        payment_method is not None
        and not is_valid_identifier(payment_method)
    ):

        raise HistoricalFeatureExtractionError(
            "Invalid payment method"
        )

    window_start = reference_time - window

    statement = (
        select(
            func.count(Payment.id).filter(
                Payment.status
                == SUCCESSFUL_PAYMENT_STATUS
            ).label("successful_payments"),

            func.count(Payment.id).filter(
                Payment.status
                == FAILED_PAYMENT_STATUS
            ).label("failed_payments"),
        )
        .where(
            Payment.razorpay_created_at >= window_start,

            Payment.razorpay_created_at < reference_time,

            Payment.razorpay_payment_id
            != context.payment_id,

            Payment.currency == context.currency,

            Payment.status.in_(
                TERMINAL_PAYMENT_STATUSES
            ),
        )
    )

    if bank is not None:

        statement = statement.where(
            Payment.bank == bank
        )

    if payment_method is not None:

        statement = statement.where(
            Payment.method == payment_method
        )

    result = await session.execute(statement)

    record = result.one()

    return HistoricalPaymentStatistics(
        successful_payments=int(
            record.successful_payments
        ),

        failed_payments=int(
            record.failed_payments
        ),
    )


async def extract_bank_statistics(
    session: AsyncSession,
    *,
    context: PaymentFeatureContext,
) -> HistoricalPaymentStatistics | None:

    if not is_valid_identifier(context.bank):

        return None

    return await query_payment_statistics(
        session,

        context=context,

        window=BANK_HISTORY_WINDOW,

        bank=context.bank,
    )


async def extract_method_statistics(
    session: AsyncSession,
    *,
    context: PaymentFeatureContext,
) -> HistoricalPaymentStatistics | None:

    if not is_valid_identifier(
        context.payment_method
    ):

        return None

    return await query_payment_statistics(
        session,

        context=context,

        window=METHOD_HISTORY_WINDOW,

        payment_method=context.payment_method,
    )


def build_historical_feature_result(
    *,
    context: PaymentFeatureContext,

    bank_statistics:
        HistoricalPaymentStatistics | None,

    method_statistics:
        HistoricalPaymentStatistics | None,
) -> HistoricalFeatureResult:

    validate_reference_time(
        context.payment_created_at
    )

    bank_success_rate = None

    bank_failure_count = None

    method_success_rate = None

    reasons: dict[str, str] = {}

    # Handle bank historical features.
    if not is_valid_identifier(context.bank):

        reasons["bank_success_rate_1h"] = (
            "BANK_IDENTIFIER_UNAVAILABLE"
        )

        reasons["bank_failure_count_1h"] = (
            "BANK_IDENTIFIER_UNAVAILABLE"
        )

    elif bank_statistics is None:

        reasons["bank_success_rate_1h"] = (
            "BANK_STATISTICS_UNAVAILABLE"
        )

        reasons["bank_failure_count_1h"] = (
            "BANK_STATISTICS_UNAVAILABLE"
        )

    elif bank_statistics.total_payments == 0:

        reasons["bank_success_rate_1h"] = (
            "INSUFFICIENT_BANK_HISTORY"
        )

        reasons["bank_failure_count_1h"] = (
            "INSUFFICIENT_BANK_HISTORY"
        )

    elif not HISTORICAL_FEATURE_CONTRACT_CONFIRMED:

        reasons["bank_success_rate_1h"] = (
            "TRAINING_HISTORICAL_CONTRACT_UNCONFIRMED"
        )

        reasons["bank_failure_count_1h"] = (
            "TRAINING_HISTORICAL_CONTRACT_UNCONFIRMED"
        )

    else:

        bank_success_rate = (
            bank_statistics.success_rate
        )

        bank_failure_count = (
            bank_statistics.failed_payments
        )

    # Handle payment method historical features.
    if not is_valid_identifier(
        context.payment_method
    ):

        reasons["method_success_rate_1h"] = (
            "PAYMENT_METHOD_UNAVAILABLE"
        )

    elif method_statistics is None:

        reasons["method_success_rate_1h"] = (
            "METHOD_STATISTICS_UNAVAILABLE"
        )

    elif method_statistics.total_payments == 0:

        reasons["method_success_rate_1h"] = (
            "INSUFFICIENT_METHOD_HISTORY"
        )

    elif not HISTORICAL_FEATURE_CONTRACT_CONFIRMED:

        reasons["method_success_rate_1h"] = (
            "TRAINING_HISTORICAL_CONTRACT_UNCONFIRMED"
        )

    else:

        method_success_rate = (
            method_statistics.success_rate
        )

    # Customer identifiers are not currently persisted.
    reasons["customer_success_rate_30d"] = (
        "CUSTOMER_IDENTIFIER_UNAVAILABLE"
    )

    reasons["customer_failure_count_7d"] = (
        "CUSTOMER_IDENTIFIER_UNAVAILABLE"
    )

    return HistoricalFeatureResult(

        bank_statistics=bank_statistics,

        method_statistics=method_statistics,

        bank_success_rate_1h=bank_success_rate,

        bank_failure_count_1h=bank_failure_count,

        method_success_rate_1h=method_success_rate,

        customer_success_rate_30d=None,

        customer_failure_count_7d=None,

        unavailable_reasons=tuple(
            reasons.items()
        ),

        reference_time=context.payment_created_at,
    )


async def extract_historical_features(
    session: AsyncSession,
    *,
    context: PaymentFeatureContext,
) -> HistoricalFeatureResult:

    validate_reference_time(
        context.payment_created_at
    )

    bank_statistics = await extract_bank_statistics(
        session,

        context=context,
    )

    method_statistics = await extract_method_statistics(
        session,

        context=context,
    )

    return build_historical_feature_result(
        context=context,

        bank_statistics=bank_statistics,

        method_statistics=method_statistics,
    )