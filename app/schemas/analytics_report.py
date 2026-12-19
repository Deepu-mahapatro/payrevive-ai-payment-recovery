"""Validated time-series and analytics report schemas."""

from typing import Literal

from pydantic import model_validator

from app.schemas.analytics import (
    AnalyticsBaseModel,
    AnalyticsMetadata,
    AnalyticsTimeSeriesPoint,
    PaymentAnalyticsSummary,
    Percentage,
    Count,
)

from app.services.analytics_calculation_service import (
    analytics_calculation_service,
)


class PaymentTimeSeriesPoint(AnalyticsTimeSeriesPoint):

    other_payments: Count

    payment_success_rate: Percentage | None

    payment_failure_rate: Percentage | None

    successful_payment_value_paise: Count

    failed_payment_value_paise: Count

    verified_recovered_amount_paise: Literal[0] = 0

    @model_validator(mode="after")
    def validate_metrics(self):

        expected = (
            analytics_calculation_service.payment_summary(
                total_payments=self.total_payments,
                successful_payments=self.successful_payments,
                failed_payments=self.failed_payments,
            )
        )

        for field, value in expected.items():

            if getattr(self, field) != value:

                raise ValueError(
                    f"Inconsistent time-series metric: {field}"
                )

        if (
            self.successful_payments == 0
            and self.successful_payment_value_paise != 0
        ):

            raise ValueError(
                "Successful payment value without payments."
            )

        if (
            self.failed_payments == 0
            and self.failed_payment_value_paise != 0
        ):

            raise ValueError(
                "Failed payment value without payments."
            )

        return self


class PaymentTimeSeriesResponse(AnalyticsBaseModel):

    metadata: AnalyticsMetadata

    interval: Literal["day", "week", "month"]

    points: tuple[PaymentTimeSeriesPoint, ...]

    totals: PaymentAnalyticsSummary

    successful_payment_value_paise: Count

    failed_payment_value_paise: Count

    verified_recovered_amount_paise: Literal[0] = 0

    reporting_basis: Literal[
        "CREATION_DATE_CURRENT_STATE"
    ] = "CREATION_DATE_CURRENT_STATE"

    @model_validator(mode="after")
    def validate_series(self):

        if not self.points:

            raise ValueError(
                "Time-series buckets are required."
            )

        if (
            self.points[0].bucket_start
            != self.metadata.date_range.start
        ):

            raise ValueError(
                "Invalid first bucket boundary."
            )

        if (
            self.points[-1].bucket_end
            != self.metadata.date_range.end
        ):

            raise ValueError(
                "Invalid final bucket boundary."
            )

        for previous, current in zip(
            self.points,
            self.points[1:],
        ):

            if previous.bucket_end != current.bucket_start:

                raise ValueError(
                    "Time-series gap or overlap detected."
                )

        for field in (
            "total_payments",
            "successful_payments",
            "failed_payments",
            "other_payments",
        ):

            actual = sum(
                getattr(point, field)
                for point in self.points
            )

            if actual != getattr(self.totals, field):

                raise ValueError(
                    f"Time-series total mismatch: {field}"
                )

        for field in (
            "successful_payment_value_paise",
            "failed_payment_value_paise",
        ):

            actual = sum(
                getattr(point, field)
                for point in self.points
            )

            if actual != getattr(self, field):

                raise ValueError(
                    f"Time-series value mismatch: {field}"
                )

        return self


class AnalyticsReportResult(AnalyticsBaseModel):

    metadata: AnalyticsMetadata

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
    ]

    report_format: Literal["json", "csv"]

    filename: str

    content_type: Literal[
        "application/json",
        "text/csv",
    ]

    content: str

    @model_validator(mode="after")
    def validate_report(self):

        expected_type = (
            "application/json"
            if self.report_format == "json"
            else "text/csv"
        )

        if self.content_type != expected_type:

            raise ValueError(
                "Report content type mismatch."
            )

        if not self.filename.endswith(
            f".{self.report_format}"
        ):

            raise ValueError(
                "Invalid report filename extension."
            )

        if not self.content.strip():

            raise ValueError(
                "Report content cannot be empty."
            )

        return self