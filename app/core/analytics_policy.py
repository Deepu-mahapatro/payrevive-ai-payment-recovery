"""Central policies for analytics and reporting."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final


ANALYTICS_ENABLED: Final[bool] = True

ANALYTICS_READ_ONLY: Final[bool] = True

ANALYTICS_CACHE_ENABLED: Final[bool] = True

ANALYTICS_CACHE_TTL: Final[int] = 300

DEFAULT_REPORT_DAYS: Final[int] = 30

MAX_REPORT_DAYS: Final[int] = 366

DEFAULT_REPORT_LIMIT: Final[int] = 100

MAX_REPORT_LIMIT: Final[int] = 1000

MAX_REPORT_OFFSET: Final[int] = 100000

PERCENTAGE_PRECISION: Final[int] = 2

DEFAULT_CURRENCY: Final[str] = "INR"

DEFAULT_TIMEZONE: Final[str] = "UTC"

SUPPORTED_INTERVALS: Final[tuple[str, ...]] = (
    "day",
    "week",
    "month",
)

SUPPORTED_REPORT_FORMATS: Final[tuple[str, ...]] = (
    "json",
    "csv",
)

SUPPORTED_REPORT_TYPES: Final[tuple[str, ...]] = (
    "overview",
    "payments",
    "revenue",
    "failures",
    "predictions",
    "recovery_decisions",
    "recovery_executions",
    "recovery_outcomes",
    "feedback",
    "learning",
)

VERIFIED_RECOVERY_REQUIRED: Final[bool] = True

VERIFIED_ATTRIBUTION_REQUIRED: Final[bool] = True

INCLUDE_SIMULATED_RECOVERY_IN_REVENUE: Final[bool] = False

INCLUDE_BLOCKED_RECOVERY_IN_REVENUE: Final[bool] = False

LIVE_LEARNING_ALLOWED: Final[bool] = False

DEPLOYMENT_STATUS: Final[str] = "NOT_APPROVED"


@dataclass(frozen=True, slots=True)
class AnalyticsPolicy:
    """Immutable analytics configuration."""

    enabled: bool = ANALYTICS_ENABLED

    read_only: bool = ANALYTICS_READ_ONLY

    cache_enabled: bool = ANALYTICS_CACHE_ENABLED

    cache_ttl: int = ANALYTICS_CACHE_TTL

    default_report_days: int = DEFAULT_REPORT_DAYS

    max_report_days: int = MAX_REPORT_DAYS

    default_report_limit: int = DEFAULT_REPORT_LIMIT

    max_report_limit: int = MAX_REPORT_LIMIT

    max_report_offset: int = MAX_REPORT_OFFSET

    percentage_precision: int = PERCENTAGE_PRECISION

    default_currency: str = DEFAULT_CURRENCY

    default_timezone: str = DEFAULT_TIMEZONE

    verified_recovery_required: bool = (
        VERIFIED_RECOVERY_REQUIRED
    )

    verified_attribution_required: bool = (
        VERIFIED_ATTRIBUTION_REQUIRED
    )

    include_simulated_recovery: bool = (
        INCLUDE_SIMULATED_RECOVERY_IN_REVENUE
    )

    include_blocked_recovery: bool = (
        INCLUDE_BLOCKED_RECOVERY_IN_REVENUE
    )

    live_learning_allowed: bool = LIVE_LEARNING_ALLOWED

    deployment_status: str = DEPLOYMENT_STATUS

    def __post_init__(self) -> None:

        boolean_fields = (
            self.enabled,
            self.read_only,
            self.cache_enabled,
            self.verified_recovery_required,
            self.verified_attribution_required,
            self.include_simulated_recovery,
            self.include_blocked_recovery,
            self.live_learning_allowed,
        )

        if any(type(value) is not bool for value in boolean_fields):
            raise ValueError("Invalid analytics policy flags.")

        if not self.read_only:
            raise ValueError("Analytics must remain read-only.")

        if not self.verified_recovery_required:
            raise ValueError("Verified recovery is required.")

        if not self.verified_attribution_required:
            raise ValueError("Verified attribution is required.")

        if self.include_simulated_recovery:
            raise ValueError("Simulated revenue is prohibited.")

        if self.include_blocked_recovery:
            raise ValueError("Blocked recovery revenue is prohibited.")

        if self.live_learning_allowed:
            raise ValueError("Live learning is prohibited.")

        if self.deployment_status != "NOT_APPROVED":
            raise ValueError("Invalid deployment status.")

        integer_fields = (
            self.cache_ttl,
            self.default_report_days,
            self.max_report_days,
            self.default_report_limit,
            self.max_report_limit,
            self.max_report_offset,
            self.percentage_precision,
        )

        if any(type(value) is not int for value in integer_fields):
            raise ValueError("Invalid analytics policy integers.")

        if not 1 <= self.cache_ttl <= 3600:
            raise ValueError("Invalid analytics cache TTL.")

        if not (
            1
            <= self.default_report_days
            <= self.max_report_days
            <= MAX_REPORT_DAYS
        ):
            raise ValueError("Invalid reporting period.")

        if not (
            1
            <= self.default_report_limit
            <= self.max_report_limit
            <= MAX_REPORT_LIMIT
        ):
            raise ValueError("Invalid reporting limit.")

        if not 0 <= self.max_report_offset <= MAX_REPORT_OFFSET:
            raise ValueError("Invalid reporting offset.")

        if not 0 <= self.percentage_precision <= 6:
            raise ValueError("Invalid percentage precision.")

        if self.default_currency != DEFAULT_CURRENCY:
            raise ValueError("Unsupported default currency.")

        if self.default_timezone != DEFAULT_TIMEZONE:
            raise ValueError("Unsupported reporting timezone.")

    def validate_date_range(
        self,
        start: datetime,
        end: datetime,
    ) -> None:

        if not isinstance(start, datetime):
            raise ValueError("Invalid start datetime.")

        if not isinstance(end, datetime):
            raise ValueError("Invalid end datetime.")

        if (
            start.tzinfo is None
            or start.utcoffset() is None
            or end.tzinfo is None
            or end.utcoffset() is None
        ):
            raise ValueError("Timezone-aware datetimes are required.")

        from datetime import timezone

        start_utc = start.astimezone(timezone.utc)

        end_utc = end.astimezone(timezone.utc)

        if start_utc >= end_utc:
            raise ValueError("Start must precede end.")

        if end_utc - start_utc > timedelta(
            days=self.max_report_days
        ):
            raise ValueError("Reporting period exceeds maximum.")

    def validate_pagination(
        self,
        limit: int,
        offset: int,
    ) -> None:

        if type(limit) is not int:
            raise ValueError("Invalid reporting limit.")

        if type(offset) is not int:
            raise ValueError("Invalid reporting offset.")

        if not 1 <= limit <= self.max_report_limit:
            raise ValueError("Reporting limit is out of range.")

        if not 0 <= offset <= self.max_report_offset:
            raise ValueError("Reporting offset is out of range.")

    @staticmethod
    def validate_interval(interval: str) -> None:

        if interval not in SUPPORTED_INTERVALS:
            raise ValueError("Unsupported reporting interval.")

    @staticmethod
    def validate_report_format(report_format: str) -> None:

        if report_format not in SUPPORTED_REPORT_FORMATS:
            raise ValueError("Unsupported reporting format.")

    @staticmethod
    def validate_report_type(report_type: str) -> None:

        if report_type not in SUPPORTED_REPORT_TYPES:
            raise ValueError("Unsupported report type.")


analytics_policy = AnalyticsPolicy()