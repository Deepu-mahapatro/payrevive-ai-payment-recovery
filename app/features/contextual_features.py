"""Extract temporal and contextual payment features."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.features.payment_features import (
    PaymentFeatureContext,
)


# Provisional temporal feature configuration.
TEMPORAL_TIMEZONE = timezone.utc

TEMPORAL_FEATURE_CONTRACT_CONFIRMED = False

MONTH_END_CONTRACT_CONFIRMED = False


class ContextualFeatureExtractionError(ValueError):
    """Represent invalid contextual feature information."""


@dataclass(frozen=True, slots=True)
class TemporalPaymentStatistics:

    reference_time: datetime

    hour_of_day: int

    day_of_week: int

    day_of_month: int

    days_in_month: int

    is_last_calendar_day: bool

    timezone_name: str

    def to_dict(self) -> dict[str, Any]:

        return {
            "reference_time":
                self.reference_time.isoformat(),

            "hour_of_day":
                self.hour_of_day,

            "day_of_week":
                self.day_of_week,

            "day_of_month":
                self.day_of_month,

            "days_in_month":
                self.days_in_month,

            "is_last_calendar_day":
                self.is_last_calendar_day,

            "timezone":
                self.timezone_name,
        }


@dataclass(frozen=True, slots=True)
class ContextualFeatureResult:

    temporal_statistics: TemporalPaymentStatistics

    hour_of_day: int | None

    day_of_week: int | None

    is_month_end: bool | None

    is_maintenance_window: bool | None

    unavailable_reasons: tuple[tuple[str, str], ...]

    reference_time: datetime

    def get_contextual_features(self) -> dict[str, Any]:

        return {
            "hour_of_day":
                self.hour_of_day,

            "day_of_week":
                self.day_of_week,

            "is_month_end":
                self.is_month_end,

            "is_maintenance_window":
                self.is_maintenance_window,
        }

    def get_missing_contextual_features(
        self,
    ) -> tuple[str, ...]:

        return tuple(
            name
            for name, value in
            self.get_contextual_features().items()
            if value is None
        )

    def get_unavailable_feature_reasons(
        self,
    ) -> dict[str, str]:

        return dict(
            self.unavailable_reasons
        )

    def get_observed_statistics(
        self,
    ) -> dict[str, Any]:

        return self.temporal_statistics.to_dict()


def validate_contextual_timestamp(
    timestamp: datetime,
) -> None:

    if not isinstance(timestamp, datetime):

        raise ContextualFeatureExtractionError(
            "Payment timestamp must be a datetime"
        )

    if timestamp.utcoffset() is None:

        raise ContextualFeatureExtractionError(
            "Payment timestamp must be timezone-aware"
        )


def normalize_payment_timestamp(
    timestamp: datetime,
) -> datetime:

    validate_contextual_timestamp(
        timestamp
    )

    return timestamp.astimezone(
        TEMPORAL_TIMEZONE
    )


def calculate_hour_of_day(
    timestamp: datetime,
) -> int:

    normalized = normalize_payment_timestamp(
        timestamp
    )

    return normalized.hour


def calculate_day_of_week(
    timestamp: datetime,
) -> int:

    normalized = normalize_payment_timestamp(
        timestamp
    )

    # Monday = 0, Sunday = 6.
    return normalized.weekday()


def calculate_days_in_month(
    timestamp: datetime,
) -> int:

    normalized = normalize_payment_timestamp(
        timestamp
    )

    return monthrange(
        normalized.year,
        normalized.month,
    )[1]


def calculate_is_last_calendar_day(
    timestamp: datetime,
) -> bool:

    normalized = normalize_payment_timestamp(
        timestamp
    )

    days_in_month = calculate_days_in_month(
        normalized
    )

    return normalized.day == days_in_month


def build_temporal_statistics(
    timestamp: datetime,
) -> TemporalPaymentStatistics:

    normalized = normalize_payment_timestamp(
        timestamp
    )

    return TemporalPaymentStatistics(

        reference_time=normalized,

        hour_of_day=calculate_hour_of_day(
            normalized
        ),

        day_of_week=calculate_day_of_week(
            normalized
        ),

        day_of_month=normalized.day,

        days_in_month=calculate_days_in_month(
            normalized
        ),

        is_last_calendar_day=(
            calculate_is_last_calendar_day(
                normalized
            )
        ),

        timezone_name=(
            normalized.tzname()
            or "UTC"
        ),
    )


def build_contextual_feature_result(
    *,
    context: PaymentFeatureContext,
) -> ContextualFeatureResult:

    statistics = build_temporal_statistics(
        context.payment_created_at
    )

    hour_of_day = None

    day_of_week = None

    is_month_end = None

    is_maintenance_window = None

    reasons: dict[str, str] = {}

    # Protect unconfirmed temporal feature definitions.
    if TEMPORAL_FEATURE_CONTRACT_CONFIRMED:

        hour_of_day = (
            statistics.hour_of_day
        )

        day_of_week = (
            statistics.day_of_week
        )

    else:

        reasons["hour_of_day"] = (
            "TRAINING_TEMPORAL_CONTRACT_UNCONFIRMED"
        )

        reasons["day_of_week"] = (
            "TRAINING_TEMPORAL_CONTRACT_UNCONFIRMED"
        )

    # Protect unconfirmed month-end definitions.
    if (
        TEMPORAL_FEATURE_CONTRACT_CONFIRMED
        and MONTH_END_CONTRACT_CONFIRMED
    ):

        is_month_end = (
            statistics.is_last_calendar_day
        )

    else:

        reasons["is_month_end"] = (
            "TRAINING_MONTH_END_CONTRACT_UNCONFIRMED"
        )

    # Gateway downtime is not necessarily maintenance.
    reasons["is_maintenance_window"] = (
        "TRAINING_MAINTENANCE_WINDOW_RULES_UNAVAILABLE"
    )

    return ContextualFeatureResult(

        temporal_statistics=statistics,

        hour_of_day=hour_of_day,

        day_of_week=day_of_week,

        is_month_end=is_month_end,

        is_maintenance_window=(
            is_maintenance_window
        ),

        unavailable_reasons=tuple(
            reasons.items()
        ),

        reference_time=(
            context.payment_created_at
        ),
    )


def extract_contextual_features(
    *,
    context: PaymentFeatureContext,
) -> ContextualFeatureResult:

    return build_contextual_feature_result(
        context=context
    )