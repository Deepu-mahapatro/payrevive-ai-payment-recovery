"""REST API schemas for analytics and reporting."""

from typing import Literal

from pydantic import model_validator

from app.schemas.analytics import (
    AnalyticsDashboardResponse,
    AnalyticsBaseModel,
)

from app.schemas.payment_analytics import (
    PaymentAnalyticsResponse,
)

from app.schemas.prediction_analytics import (
    PredictionAnalyticsResponse,
)

from app.schemas.recovery_analytics import (
    RecoveryAnalyticsResponse,
)

from app.schemas.outcome_analytics import (
    OutcomeAnalyticsResponse,
)

from app.schemas.analytics_report import (
    PaymentTimeSeriesResponse,
)


class AnalyticsDashboardDetails(AnalyticsBaseModel):

    payment_analytics: PaymentAnalyticsResponse

    prediction_analytics: PredictionAnalyticsResponse

    recovery_analytics: RecoveryAnalyticsResponse

    outcome_analytics: OutcomeAnalyticsResponse

    time_series: PaymentTimeSeriesResponse


class AnalyticsDashboardAPIResponse(
    AnalyticsDashboardResponse
):

    served_from: Literal["DATABASE", "REDIS"]

    interval: Literal["day", "week", "month"]

    details: AnalyticsDashboardDetails

    snapshot_consistency: Literal[
        "INDEPENDENT_DATABASE_SNAPSHOTS"
    ] = "INDEPENDENT_DATABASE_SNAPSHOTS"

    @model_validator(mode="after")
    def validate_details(self):

        details = self.details

        components = (
            details.payment_analytics,
            details.prediction_analytics,
            details.recovery_analytics,
            details.outcome_analytics,
            details.time_series,
        )

        if self.metadata.source != "DATABASE":

            raise ValueError(
                "Dashboard requires database evidence."
            )

        for component in components:

            metadata = component.metadata

            if metadata.source != "DATABASE":

                raise ValueError(
                    "Invalid analytics source."
                )

            if metadata.date_range != self.metadata.date_range:

                raise ValueError(
                    "Dashboard date range mismatch."
                )

            if metadata.currency != self.metadata.currency:

                raise ValueError(
                    "Dashboard currency mismatch."
                )

        comparisons = (
            (
                self.payments,
                details.payment_analytics.payments,
            ),
            (
                self.revenue,
                details.payment_analytics.revenue,
            ),
            (
                self.failures,
                details.payment_analytics.failures,
            ),
            (
                self.predictions,
                details.prediction_analytics.predictions,
            ),
            (
                self.decisions,
                details.recovery_analytics.decisions,
            ),
            (
                self.executions,
                details.recovery_analytics.executions,
            ),
            (
                self.outcomes,
                details.outcome_analytics.outcomes,
            ),
            (
                self.feedback,
                details.outcome_analytics.feedback,
            ),
        )

        for summary, detailed_summary in comparisons:

            if summary != detailed_summary:

                raise ValueError(
                    "Dashboard summary mismatch."
                )

        if details.time_series.interval != self.interval:

            raise ValueError(
                "Dashboard interval mismatch."
            )

        return self