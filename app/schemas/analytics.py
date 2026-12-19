"""Validated request and response schemas for analytics."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.core.analytics_policy import analytics_policy

from app.core.analytics_metrics import (
    MetricUnit,
    get_metric_definition,
)

from app.services.analytics_calculation_service import (
    analytics_calculation_service,
)


Count = Annotated[int, Field(ge=0)]

Percentage = Annotated[
    Decimal,
    Field(ge=0, le=100, allow_inf_nan=False),
]

NonNegativeDecimal = Annotated[
    Decimal,
    Field(ge=0, allow_inf_nan=False),
]


class AnalyticsBaseModel(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        allow_inf_nan=False,
        hide_input_in_errors=True,
    )


class AnalyticsDateRange(AnalyticsBaseModel):

    start: datetime

    end: datetime

    @field_validator("start", "end")
    @classmethod
    def normalize_datetime(cls, value: datetime) -> datetime:

        if value.tzinfo is None or value.utcoffset() is None:

            raise ValueError(
                "Timezone-aware datetime is required."
            )

        return value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def validate_range(self):

        analytics_policy.validate_date_range(
            self.start,
            self.end,
        )

        return self

    @classmethod
    def default(cls):

        end = datetime.now(timezone.utc)

        start = end - timedelta(
            days=analytics_policy.default_report_days
        )

        return cls(
            start=start,
            end=end,
        )


class AnalyticsRequest(AnalyticsBaseModel):

    date_range: AnalyticsDateRange = Field(
        default_factory=AnalyticsDateRange.default
    )

    currency: Literal["INR"] = "INR"

    interval: Literal[
        "day",
        "week",
        "month",
    ] = "day"

    report_type: Literal[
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
    ] = "overview"

    report_format: Literal[
        "json",
        "csv",
    ] = "json"

    limit: int = analytics_policy.default_report_limit

    offset: int = 0

    @model_validator(mode="after")
    def validate_request(self):

        analytics_policy.validate_pagination(
            self.limit,
            self.offset,
        )

        analytics_policy.validate_interval(
            self.interval
        )

        analytics_policy.validate_report_type(
            self.report_type
        )

        analytics_policy.validate_report_format(
            self.report_format
        )

        return self


class AnalyticsMetricValue(AnalyticsBaseModel):

    key: str

    label: str

    unit: MetricUnit

    value: int | Decimal | None

    @model_validator(mode="after")
    def validate_metric(self):

        definition = get_metric_definition(
            self.key
        )

        if self.label != definition.label:

            raise ValueError("Metric label mismatch.")

        if self.unit != definition.unit:

            raise ValueError("Metric unit mismatch.")

        if self.value is None:

            if not definition.nullable:

                raise ValueError(
                    "Metric does not support null values."
                )

            return self

        if self.unit in {
            MetricUnit.COUNT,
            MetricUnit.PAISE,
        }:

            analytics_calculation_service.validate_count(
                self.value
            )

        else:

            number = (
                analytics_calculation_service.validate_numeric(
                    self.value
                )
            )

            if (
                self.unit == MetricUnit.PERCENTAGE
                and number > 100
            ):

                raise ValueError(
                    "Percentage cannot exceed 100."
                )

            if (
                self.unit == MetricUnit.SCORE
                and number > 1
            ):

                raise ValueError(
                    "Confidence score cannot exceed one."
                )

        return self


class PaymentAnalyticsSummary(AnalyticsBaseModel):

    total_payments: Count

    successful_payments: Count

    failed_payments: Count

    other_payments: Count

    payment_success_rate: Percentage | None

    payment_failure_rate: Percentage | None

    @model_validator(mode="after")
    def validate_summary(self):

        expected = (
            analytics_calculation_service.payment_summary(
                total_payments=self.total_payments,
                successful_payments=self.successful_payments,
                failed_payments=self.failed_payments,
            )
        )

        if self.model_dump() != expected:

            raise ValueError(
                "Inconsistent payment analytics summary."
            )

        return self


class RevenueAnalyticsSummary(AnalyticsBaseModel):

    currency: Literal["INR"] = "INR"

    successful_payment_value_paise: Count

    failed_payment_value_paise: Count

    outstanding_amount_paise: Count

    verified_recovered_amount_paise: Count

    @model_validator(mode="after")
    def validate_revenue(self):

        if self.verified_recovered_amount_paise != 0:

            raise ValueError(
                "Verified recovery revenue is unavailable "
                "under the current deployment policy."
            )

        return self


class FailureAnalyticsSummary(AnalyticsBaseModel):

    failed_payments: Count

    diagnosed_failures: Count

    diagnosis_coverage: Percentage | None

    @model_validator(mode="after")
    def validate_summary(self):

        expected = (
            analytics_calculation_service.percentage(
                self.diagnosed_failures,
                self.failed_payments,
            )
        )

        if self.diagnosis_coverage != expected:

            raise ValueError(
                "Invalid diagnosis coverage."
            )

        return self


class PredictionAnalyticsSummary(AnalyticsBaseModel):

    total_predictions: Count

    confidence_sample_count: Count

    average_prediction_confidence: Annotated[
        Decimal,
        Field(ge=0, le=1),
    ] | None

    @model_validator(mode="after")
    def validate_summary(self):

        if (
            self.confidence_sample_count
            > self.total_predictions
        ):

            raise ValueError(
                "Confidence samples exceed prediction count."
            )

        if (
            self.confidence_sample_count == 0
            and self.average_prediction_confidence is not None
        ):

            raise ValueError(
                "Confidence requires prediction evidence."
            )

        if (
            self.confidence_sample_count > 0
            and self.average_prediction_confidence is None
        ):

            raise ValueError(
                "Average confidence is required."
            )

        return self


class RecoveryDecisionAnalyticsSummary(
    AnalyticsBaseModel
):

    total_recovery_decisions: Count

    latency_sample_count: Count

    average_decision_latency_ms: (
        NonNegativeDecimal | None
    )

    @model_validator(mode="after")
    def validate_summary(self):

        if (
            self.latency_sample_count
            > self.total_recovery_decisions
        ):

            raise ValueError(
                "Latency samples exceed decision count."
            )

        if (
            self.latency_sample_count == 0
            and self.average_decision_latency_ms is not None
        ):

            raise ValueError(
                "Average latency requires evidence."
            )

        if (
            self.latency_sample_count > 0
            and self.average_decision_latency_ms is None
        ):

            raise ValueError(
                "Average decision latency is required."
            )

        return self


class RecoveryExecutionAnalyticsSummary(
    AnalyticsBaseModel
):

    total_recovery_executions: Count

    blocked_executions: Count

    stopped_executions: Count

    simulation_only: Literal[True] = True

    execution_authorized: Literal[False] = False

    @model_validator(mode="after")
    def validate_summary(self):

        if (
            self.blocked_executions
            + self.stopped_executions
            != self.total_recovery_executions
        ):

            raise ValueError(
                "Execution categories do not match total."
            )

        return self


class RecoveryOutcomeAnalyticsSummary(
    AnalyticsBaseModel
):

    total_recovery_outcomes: Count

    blocked_outcomes: Count

    stopped_outcomes: Count

    verified_successful_recoveries: Literal[0] = 0

    verified_failed_recoveries: Literal[0] = 0

    verified_terminal_outcomes: Literal[0] = 0

    recovery_success_rate: None = None

    verified_recovered_amount_paise: Literal[0] = 0

    @model_validator(mode="after")
    def validate_summary(self):

        if (
            self.blocked_outcomes
            + self.stopped_outcomes
            != self.total_recovery_outcomes
        ):

            raise ValueError(
                "Outcome categories do not match total."
            )

        return self


class FeedbackAnalyticsSummary(AnalyticsBaseModel):

    total_feedback_records: Count

    eligible_feedback_records: Literal[0] = 0

    assigned_rewards: Literal[0] = 0

    posterior_updates: Literal[0] = 0

    learning_allowed: Literal[False] = False

    live_learning_enabled: Literal[False] = False

    learning_mode: Literal["DISABLED"] = "DISABLED"

    deployment_status: Literal[
        "NOT_APPROVED"
    ] = "NOT_APPROVED"


class AnalyticsDistributionItem(AnalyticsBaseModel):

    category: str = Field(
        min_length=1,
        max_length=200,
    )

    count: Count

    percentage: Percentage | None

    @field_validator("category")
    @classmethod
    def validate_category(cls, value: str) -> str:

        if not value.strip():

            raise ValueError(
                "Distribution category cannot be empty."
            )

        return value


class AnalyticsDistribution(AnalyticsBaseModel):

    total: Count

    items: tuple[AnalyticsDistributionItem, ...]

    @model_validator(mode="after")
    def validate_distribution(self):

        categories = [
            item.category
            for item in self.items
        ]

        if len(categories) != len(set(categories)):

            raise ValueError(
                "Duplicate distribution categories."
            )

        expected = (
            analytics_calculation_service.distribution(
                {
                    item.category: item.count
                    for item in self.items
                }
            )
        )

        actual = {
            "total": self.total,
            "items": [
                item.model_dump()
                for item in self.items
            ],
        }

        if actual != expected:

            raise ValueError(
                "Inconsistent analytics distribution."
            )

        return self


class AnalyticsTimeSeriesPoint(AnalyticsBaseModel):

    bucket_start: datetime

    bucket_end: datetime

    total_payments: Count

    successful_payments: Count

    failed_payments: Count

    @model_validator(mode="after")
    def validate_point(self):

        analytics_policy.validate_date_range(
            self.bucket_start,
            self.bucket_end,
        )

        if (
            self.successful_payments
            + self.failed_payments
            > self.total_payments
        ):

            raise ValueError(
                "Invalid time-series payment totals."
            )

        return self


class AnalyticsMetadata(AnalyticsBaseModel):

    schema_version: Literal["1.0.0"] = "1.0.0"

    source: Literal[
        "DATABASE",
        "CONTROLLED_TEST",
    ]

    date_range: AnalyticsDateRange

    currency: Literal["INR"] = "INR"

    timezone: Literal["UTC"] = "UTC"

    generated_at: datetime = Field(
        default_factory=lambda: datetime.now(
            timezone.utc
        )
    )

    read_only: Literal[True] = True

    simulation_only: Literal[True] = True

    execution_authorized: Literal[False] = False

    live_learning_enabled: Literal[False] = False

    deployment_status: Literal[
        "NOT_APPROVED"
    ] = "NOT_APPROVED"

    @field_validator("generated_at")
    @classmethod
    def validate_timestamp(cls, value: datetime):

        if value.tzinfo is None or value.utcoffset() is None:

            raise ValueError(
                "Generated timestamp must be timezone-aware."
            )

        return value.astimezone(timezone.utc)


class AnalyticsDashboardResponse(AnalyticsBaseModel):

    metadata: AnalyticsMetadata

    payments: PaymentAnalyticsSummary

    revenue: RevenueAnalyticsSummary

    failures: FailureAnalyticsSummary

    predictions: PredictionAnalyticsSummary

    decisions: RecoveryDecisionAnalyticsSummary

    executions: RecoveryExecutionAnalyticsSummary

    outcomes: RecoveryOutcomeAnalyticsSummary

    feedback: FeedbackAnalyticsSummary

    @model_validator(mode="after")
    def validate_dashboard(self):

        if (
            self.failures.failed_payments
            != self.payments.failed_payments
        ):

            raise ValueError(
                "Payment and failure totals do not match."
            )

        if self.revenue.currency != self.metadata.currency:

            raise ValueError(
                "Analytics currency mismatch."
            )

        if (
            self.revenue.verified_recovered_amount_paise
            != self.outcomes.verified_recovered_amount_paise
        ):

            raise ValueError(
                "Recovered revenue mismatch."
            )

        return self