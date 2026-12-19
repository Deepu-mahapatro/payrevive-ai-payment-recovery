"""Build validated analytics summaries from aggregated inputs."""

from decimal import Decimal
from typing import Iterable

from app.core.analytics_metrics import (
    get_metric_definition,
)

from app.schemas.analytics import (
    AnalyticsDateRange,
    AnalyticsRequest,
    AnalyticsMetricValue,
    PaymentAnalyticsSummary,
    RevenueAnalyticsSummary,
    FailureAnalyticsSummary,
    PredictionAnalyticsSummary,
    RecoveryDecisionAnalyticsSummary,
    RecoveryExecutionAnalyticsSummary,
    RecoveryOutcomeAnalyticsSummary,
    FeedbackAnalyticsSummary,
    AnalyticsDistributionItem,
    AnalyticsDistribution,
    AnalyticsMetadata,
    AnalyticsDashboardResponse,
)

from app.services.analytics_calculation_service import (
    analytics_calculation_service,
)


class AnalyticsAggregationService:

    def __init__(self):

        self.calculator = (
            analytics_calculation_service
        )

    @staticmethod
    def build_metric(
        *,
        key: str,
        value: int | Decimal | None,
    ) -> AnalyticsMetricValue:

        definition = get_metric_definition(key)

        return AnalyticsMetricValue(
            key=definition.key,
            label=definition.label,
            unit=definition.unit,
            value=value,
        )

    def aggregate_payments(
        self,
        *,
        total_payments: int,
        successful_payments: int,
        failed_payments: int,
    ) -> PaymentAnalyticsSummary:

        summary = self.calculator.payment_summary(
            total_payments=total_payments,
            successful_payments=successful_payments,
            failed_payments=failed_payments,
        )

        return PaymentAnalyticsSummary(
            **summary
        )

    def aggregate_revenue(
        self,
        *,
        successful_payment_amounts: Iterable[int],
        failed_payment_amounts: Iterable[int],
        outstanding_order_amounts: Iterable[int],
        currency: str = "INR",
    ) -> RevenueAnalyticsSummary:

        return RevenueAnalyticsSummary(
            currency=currency,
            successful_payment_value_paise=(
                self.calculator.sum_amounts(
                    successful_payment_amounts
                )
            ),
            failed_payment_value_paise=(
                self.calculator.sum_amounts(
                    failed_payment_amounts
                )
            ),
            outstanding_amount_paise=(
                self.calculator.sum_amounts(
                    outstanding_order_amounts
                )
            ),
            verified_recovered_amount_paise=0,
        )

    def aggregate_failures(
        self,
        *,
        failed_payments: int,
        diagnosed_failures: int,
    ) -> FailureAnalyticsSummary:

        return FailureAnalyticsSummary(
            failed_payments=failed_payments,
            diagnosed_failures=diagnosed_failures,
            diagnosis_coverage=(
                self.calculator.percentage(
                    diagnosed_failures,
                    failed_payments,
                )
            ),
        )

    def aggregate_predictions(
        self,
        *,
        total_predictions: int,
        confidence_scores: Iterable[
            int | float | Decimal
        ],
    ) -> PredictionAnalyticsSummary:

        total = self.calculator.validate_count(
            total_predictions
        )

        scores = tuple(confidence_scores)

        return PredictionAnalyticsSummary(
            total_predictions=total,
            confidence_sample_count=len(scores),
            average_prediction_confidence=(
                self.calculator.average_confidence(
                    scores
                )
            ),
        )

    def aggregate_decisions(
        self,
        *,
        total_recovery_decisions: int,
        latency_values_ms: Iterable[
            int | float | Decimal
        ],
    ) -> RecoveryDecisionAnalyticsSummary:

        total = self.calculator.validate_count(
            total_recovery_decisions
        )

        latencies = tuple(latency_values_ms)

        return RecoveryDecisionAnalyticsSummary(
            total_recovery_decisions=total,
            latency_sample_count=len(latencies),
            average_decision_latency_ms=(
                self.calculator.average(
                    latencies,
                    precision=2,
                )
            ),
        )

    def aggregate_executions(
        self,
        *,
        blocked_executions: int,
        stopped_executions: int,
    ) -> RecoveryExecutionAnalyticsSummary:

        blocked = self.calculator.validate_count(
            blocked_executions
        )

        stopped = self.calculator.validate_count(
            stopped_executions
        )

        return RecoveryExecutionAnalyticsSummary(
            total_recovery_executions=blocked + stopped,
            blocked_executions=blocked,
            stopped_executions=stopped,
        )

    def aggregate_outcomes(
        self,
        *,
        blocked_outcomes: int,
        stopped_outcomes: int,
    ) -> RecoveryOutcomeAnalyticsSummary:

        blocked = self.calculator.validate_count(
            blocked_outcomes
        )

        stopped = self.calculator.validate_count(
            stopped_outcomes
        )

        return RecoveryOutcomeAnalyticsSummary(
            total_recovery_outcomes=blocked + stopped,
            blocked_outcomes=blocked,
            stopped_outcomes=stopped,
        )

    def aggregate_feedback(
        self,
        *,
        total_feedback_records: int,
    ) -> FeedbackAnalyticsSummary:

        total = self.calculator.validate_count(
            total_feedback_records
        )

        return FeedbackAnalyticsSummary(
            total_feedback_records=total
        )

    def aggregate_distribution(
        self,
        *,
        counts: dict[str, int],
    ) -> AnalyticsDistribution:

        result = self.calculator.distribution(
            counts
        )

        return AnalyticsDistribution(
            total=result["total"],
            items=tuple(
                AnalyticsDistributionItem(**item)
                for item in result["items"]
            ),
        )

    @staticmethod
    def build_metadata(
        *,
        date_range: AnalyticsDateRange,
        source: str,
        currency: str = "INR",
    ) -> AnalyticsMetadata:

        return AnalyticsMetadata(
            date_range=date_range,
            source=source,
            currency=currency,
        )

    def build_dashboard(
        self,
        *,
        request: AnalyticsRequest,
        payments: PaymentAnalyticsSummary,
        revenue: RevenueAnalyticsSummary,
        failures: FailureAnalyticsSummary,
        predictions: PredictionAnalyticsSummary,
        decisions: RecoveryDecisionAnalyticsSummary,
        executions: RecoveryExecutionAnalyticsSummary,
        outcomes: RecoveryOutcomeAnalyticsSummary,
        feedback: FeedbackAnalyticsSummary,
        source: str,
    ) -> AnalyticsDashboardResponse:

        metadata = self.build_metadata(
            date_range=request.date_range,
            currency=request.currency,
            source=source,
        )

        dashboard = AnalyticsDashboardResponse(
            metadata=metadata,
            payments=payments,
            revenue=revenue,
            failures=failures,
            predictions=predictions,
            decisions=decisions,
            executions=executions,
            outcomes=outcomes,
            feedback=feedback,
        )

        return AnalyticsDashboardResponse.model_validate_json(
            dashboard.model_dump_json()
        )


analytics_aggregation_service = (
    AnalyticsAggregationService()
)