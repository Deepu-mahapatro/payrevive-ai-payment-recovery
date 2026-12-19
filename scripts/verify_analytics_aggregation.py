"""Verify analytics schemas and aggregation services."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.core.analytics_metrics import MetricUnit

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
    AnalyticsDistribution,
    AnalyticsDistributionItem,
    AnalyticsTimeSeriesPoint,
    AnalyticsMetadata,
    AnalyticsDashboardResponse,
)

from app.services.analytics_aggregation_service import (
    analytics_aggregation_service,
)


class Verification:

    def __init__(self):

        self.passed = 0

        self.failed = 0

    def check(self, description, condition):

        if condition:

            self.passed += 1

            print(f"[PASSED] {description}")

        else:

            self.failed += 1

            print(f"[FAILED] {description}")

    def rejects(self, description, operation):

        try:

            operation()

        except (ValueError, TypeError, AttributeError):

            self.check(description, True)

        except Exception as exc:

            self.check(
                f"{description}: {type(exc).__name__}",
                False,
            )

        else:

            self.check(description, False)

    def finish(self):

        total = self.passed + self.failed

        print("\n" + "=" * 65)

        print("ANALYTICS AGGREGATION VERIFICATION")

        print("=" * 65)

        print(f"Total checks  : {total}")

        print(f"Passed        : {self.passed}")

        print(f"Failed        : {self.failed}")

        print(
            "Status        : "
            + (
                "PASSED"
                if self.failed == 0
                else "FAILED"
            )
        )

        return 0 if self.failed == 0 else 1


service = analytics_aggregation_service


def verify_requests(v):

    request = AnalyticsRequest()

    v.check(
        "Default reporting period",
        request.date_range.end
        - request.date_range.start
        == timedelta(days=30),
    )

    expected = {
        "currency": "INR",
        "interval": "day",
        "report_type": "overview",
        "report_format": "json",
        "limit": 100,
        "offset": 0,
    }

    for field, value in expected.items():

        v.check(
            f"Default request: {field}",
            getattr(request, field) == value,
        )

    invalid_requests = (
        {"currency": "USD"},
        {"interval": "year"},
        {"report_type": "unknown"},
        {"report_format": "exe"},
        {"limit": 0},
        {"limit": 1001},
        {"limit": True},
        {"limit": "100"},
        {"offset": -1},
        {"offset": 100001},
        {"offset": False},
        {"unknown_field": True},
    )

    for changes in invalid_requests:

        v.rejects(
            f"Invalid request rejected: {changes}",
            lambda changes=changes:
                AnalyticsRequest(**changes),
        )

    v.rejects(
        "Request is immutable",
        lambda: setattr(request, "limit", 50),
    )

    start = datetime(
        2026, 1, 1,
        tzinfo=timezone.utc,
    )

    for days in (1, 30, 366):

        result = AnalyticsDateRange(
            start=start,
            end=start + timedelta(days=days),
        )

        v.check(
            f"Valid date range: {days} days",
            result.end - result.start
            == timedelta(days=days),
        )

    invalid_ranges = (
        (start, start),
        (start, start - timedelta(days=1)),
        (start, start + timedelta(days=367)),
        (start.replace(tzinfo=None), start),
        (start, start.replace(tzinfo=None)),
    )

    for index, (begin, end) in enumerate(
        invalid_ranges,
        start=1,
    ):

        v.rejects(
            f"Invalid date range: {index}",
            lambda begin=begin, end=end:
                AnalyticsDateRange(
                    start=begin,
                    end=end,
                ),
        )

    india_timezone = timezone(
        timedelta(hours=5, minutes=30)
    )

    result = AnalyticsDateRange(
        start=datetime(
            2026, 1, 1,
            5, 30,
            tzinfo=india_timezone,
        ),
        end=datetime(
            2026, 1, 2,
            5, 30,
            tzinfo=india_timezone,
        ),
    )

    v.check(
        "Timezone normalization to UTC",
        result.start == start
        and result.start.tzinfo == timezone.utc,
    )

    v.check(
        "Request JSON round-trip",
        AnalyticsRequest.model_validate_json(
            request.model_dump_json()
        ) == request,
    )


def verify_metrics(v):

    cases = (
        ("total_payments", 100),
        ("failed_payments", 20),
        ("payment_success_rate", Decimal("80.00")),
        ("payment_failure_rate", Decimal("20.00")),
        ("recovery_success_rate", None),
        ("outstanding_amount_paise", 50000),
        (
            "average_prediction_confidence",
            Decimal("0.9500"),
        ),
        (
            "average_decision_latency_ms",
            Decimal("12.50"),
        ),
    )

    for key, value in cases:

        result = service.build_metric(
            key=key,
            value=value,
        )

        v.check(
            f"Valid metric: {key}",
            result.key == key
            and result.value == value,
        )

    invalid_cases = (
        ("unknown", 10),
        ("total_payments", -1),
        ("total_payments", True),
        ("total_payments", None),
        ("total_payments", Decimal("1.5")),
        ("payment_success_rate", Decimal("101")),
        ("payment_failure_rate", Decimal("-1")),
        ("average_prediction_confidence", Decimal("1.1")),
        ("outstanding_amount_paise", -1),
    )

    for key, value in invalid_cases:

        v.rejects(
            f"Invalid metric: {key}={value}",
            lambda key=key, value=value:
                service.build_metric(
                    key=key,
                    value=value,
                ),
        )

    v.rejects(
        "Metric label mismatch rejected",
        lambda: AnalyticsMetricValue(
            key="total_payments",
            label="Incorrect label",
            unit=MetricUnit.COUNT,
            value=100,
        ),
    )

    v.rejects(
        "Metric unit mismatch rejected",
        lambda: AnalyticsMetricValue(
            key="total_payments",
            label="Total Payments",
            unit=MetricUnit.PAISE,
            value=100,
        ),
    )


def verify_payments(v):

    result = service.aggregate_payments(
        total_payments=1000,
        successful_payments=800,
        failed_payments=150,
    )

    expected = {
        "total_payments": 1000,
        "successful_payments": 800,
        "failed_payments": 150,
        "other_payments": 50,
        "payment_success_rate": Decimal("80.00"),
        "payment_failure_rate": Decimal("15.00"),
    }

    for field, value in expected.items():

        v.check(
            f"Payment aggregation: {field}",
            getattr(result, field) == value,
        )

    empty = service.aggregate_payments(
        total_payments=0,
        successful_payments=0,
        failed_payments=0,
    )

    v.check(
        "Empty payment aggregation",
        empty.total_payments == 0
        and empty.other_payments == 0,
    )

    v.check(
        "Empty payment rates are undefined",
        empty.payment_success_rate is None
        and empty.payment_failure_rate is None,
    )

    invalid_cases = (
        (-1, 0, 0),
        (100, -1, 0),
        (100, 0, -1),
        (100, 80, 30),
        (True, 0, 0),
    )

    for total, successful, failed in invalid_cases:

        v.rejects(
            f"Invalid payment totals: {total}, "
            f"{successful}, {failed}",
            lambda total=total,
                   successful=successful,
                   failed=failed:
                service.aggregate_payments(
                    total_payments=total,
                    successful_payments=successful,
                    failed_payments=failed,
                ),
        )

    v.rejects(
        "Inconsistent payment percentage rejected",
        lambda: PaymentAnalyticsSummary(
            **{
                **expected,
                "payment_success_rate": Decimal("90"),
            }
        ),
    )


def verify_revenue(v):

    result = service.aggregate_revenue(
        successful_payment_amounts=[
            10000,
            20000,
            30000,
        ],
        failed_payment_amounts=[
            5000,
            15000,
        ],
        outstanding_order_amounts=[
            10000,
            25000,
        ],
    )

    expected = {
        "currency": "INR",
        "successful_payment_value_paise": 60000,
        "failed_payment_value_paise": 20000,
        "outstanding_amount_paise": 35000,
        "verified_recovered_amount_paise": 0,
    }

    for field, value in expected.items():

        v.check(
            f"Revenue aggregation: {field}",
            getattr(result, field) == value,
        )

    empty = service.aggregate_revenue(
        successful_payment_amounts=[],
        failed_payment_amounts=[],
        outstanding_order_amounts=[],
    )

    v.check(
        "Empty revenue aggregation",
        empty.successful_payment_value_paise == 0
        and empty.failed_payment_value_paise == 0
        and empty.outstanding_amount_paise == 0,
    )

    v.rejects(
        "Negative payment amount rejected",
        lambda: service.aggregate_revenue(
            successful_payment_amounts=[-1],
            failed_payment_amounts=[],
            outstanding_order_amounts=[],
        ),
    )

    v.rejects(
        "Unsupported currency rejected",
        lambda: service.aggregate_revenue(
            successful_payment_amounts=[],
            failed_payment_amounts=[],
            outstanding_order_amounts=[],
            currency="USD",
        ),
    )

    v.rejects(
        "Unapproved recovered revenue rejected",
        lambda: RevenueAnalyticsSummary(
            **{
                **expected,
                "verified_recovered_amount_paise": 10000,
            }
        ),
    )


def verify_failures(v):

    result = service.aggregate_failures(
        failed_payments=100,
        diagnosed_failures=80,
    )

    v.check(
        "Failed payment count",
        result.failed_payments == 100,
    )

    v.check(
        "Diagnosed failure count",
        result.diagnosed_failures == 80,
    )

    v.check(
        "Diagnosis coverage",
        result.diagnosis_coverage
        == Decimal("80.00"),
    )

    v.check(
        "Empty diagnosis coverage",
        service.aggregate_failures(
            failed_payments=0,
            diagnosed_failures=0,
        ).diagnosis_coverage is None,
    )

    v.rejects(
        "Diagnosed failures exceed failed payments",
        lambda: service.aggregate_failures(
            failed_payments=10,
            diagnosed_failures=11,
        ),
    )

    v.rejects(
        "Incorrect diagnosis coverage rejected",
        lambda: FailureAnalyticsSummary(
            failed_payments=100,
            diagnosed_failures=80,
            diagnosis_coverage=Decimal("90"),
        ),
    )


def verify_predictions(v):

    result = service.aggregate_predictions(
        total_predictions=4,
        confidence_scores=[0.8, 0.9, 1.0],
    )

    v.check(
        "Prediction count",
        result.total_predictions == 4,
    )

    v.check(
        "Confidence sample count",
        result.confidence_sample_count == 3,
    )

    v.check(
        "Average prediction confidence",
        result.average_prediction_confidence
        == Decimal("0.9000"),
    )

    v.check(
        "Empty prediction confidence",
        service.aggregate_predictions(
            total_predictions=0,
            confidence_scores=[],
        ).average_prediction_confidence is None,
    )

    v.rejects(
        "Confidence above one rejected",
        lambda: service.aggregate_predictions(
            total_predictions=1,
            confidence_scores=[1.1],
        ),
    )

    v.rejects(
        "Negative confidence rejected",
        lambda: service.aggregate_predictions(
            total_predictions=1,
            confidence_scores=[-0.1],
        ),
    )

    v.rejects(
        "Excess confidence samples rejected",
        lambda: service.aggregate_predictions(
            total_predictions=1,
            confidence_scores=[0.8, 0.9],
        ),
    )

    v.rejects(
        "Confidence without evidence rejected",
        lambda: PredictionAnalyticsSummary(
            total_predictions=0,
            confidence_sample_count=0,
            average_prediction_confidence=Decimal("0.9"),
        ),
    )

    v.rejects(
        "Missing confidence average rejected",
        lambda: PredictionAnalyticsSummary(
            total_predictions=1,
            confidence_sample_count=1,
            average_prediction_confidence=None,
        ),
    )


def verify_decisions(v):

    result = service.aggregate_decisions(
        total_recovery_decisions=3,
        latency_values_ms=[10, 20, 30],
    )

    v.check(
        "Recovery decision count",
        result.total_recovery_decisions == 3,
    )

    v.check(
        "Latency sample count",
        result.latency_sample_count == 3,
    )

    v.check(
        "Average decision latency",
        result.average_decision_latency_ms
        == Decimal("20.00"),
    )

    v.check(
        "Empty decision latency",
        service.aggregate_decisions(
            total_recovery_decisions=0,
            latency_values_ms=[],
        ).average_decision_latency_ms is None,
    )

    v.rejects(
        "Negative latency rejected",
        lambda: service.aggregate_decisions(
            total_recovery_decisions=1,
            latency_values_ms=[-1],
        ),
    )

    v.rejects(
        "Excess latency samples rejected",
        lambda: service.aggregate_decisions(
            total_recovery_decisions=1,
            latency_values_ms=[10, 20],
        ),
    )

    v.rejects(
        "Latency without evidence rejected",
        lambda: RecoveryDecisionAnalyticsSummary(
            total_recovery_decisions=0,
            latency_sample_count=0,
            average_decision_latency_ms=Decimal("10"),
        ),
    )

    v.rejects(
        "Missing latency average rejected",
        lambda: RecoveryDecisionAnalyticsSummary(
            total_recovery_decisions=1,
            latency_sample_count=1,
            average_decision_latency_ms=None,
        ),
    )


def verify_recovery(v):

    executions = service.aggregate_executions(
        blocked_executions=60,
        stopped_executions=40,
    )

    expected = {
        "total_recovery_executions": 100,
        "blocked_executions": 60,
        "stopped_executions": 40,
        "simulation_only": True,
        "execution_authorized": False,
    }

    for field, value in expected.items():

        v.check(
            f"Execution aggregation: {field}",
            getattr(executions, field) == value,
        )

    v.rejects(
        "Inconsistent execution totals rejected",
        lambda: RecoveryExecutionAnalyticsSummary(
            **{
                **expected,
                "total_recovery_executions": 101,
            }
        ),
    )

    v.rejects(
        "Authorized execution flag rejected",
        lambda: RecoveryExecutionAnalyticsSummary(
            **{
                **expected,
                "execution_authorized": True,
            }
        ),
    )

    v.rejects(
        "Negative execution count rejected",
        lambda: service.aggregate_executions(
            blocked_executions=-1,
            stopped_executions=0,
        ),
    )

    outcomes = service.aggregate_outcomes(
        blocked_outcomes=60,
        stopped_outcomes=40,
    )

    expected = {
        "total_recovery_outcomes": 100,
        "blocked_outcomes": 60,
        "stopped_outcomes": 40,
        "verified_successful_recoveries": 0,
        "verified_failed_recoveries": 0,
        "verified_terminal_outcomes": 0,
        "recovery_success_rate": None,
        "verified_recovered_amount_paise": 0,
    }

    for field, value in expected.items():

        v.check(
            f"Outcome aggregation: {field}",
            getattr(outcomes, field) == value,
        )

    invalid_outcomes = (
        {"total_recovery_outcomes": 101},
        {"verified_successful_recoveries": 1},
        {"verified_failed_recoveries": 1},
        {"verified_terminal_outcomes": 1},
        {"recovery_success_rate": Decimal("100")},
        {"verified_recovered_amount_paise": 10000},
    )

    for changes in invalid_outcomes:

        v.rejects(
            f"Unsafe outcome rejected: {changes}",
            lambda changes=changes:
                RecoveryOutcomeAnalyticsSummary(
                    **{
                        **expected,
                        **changes,
                    }
                ),
        )

    feedback = service.aggregate_feedback(
        total_feedback_records=100
    )

    expected = {
        "total_feedback_records": 100,
        "eligible_feedback_records": 0,
        "assigned_rewards": 0,
        "posterior_updates": 0,
        "learning_allowed": False,
        "live_learning_enabled": False,
        "learning_mode": "DISABLED",
        "deployment_status": "NOT_APPROVED",
    }

    for field, value in expected.items():

        v.check(
            f"Feedback aggregation: {field}",
            getattr(feedback, field) == value,
        )

    invalid_feedback = (
        {"eligible_feedback_records": 1},
        {"assigned_rewards": 1},
        {"posterior_updates": 1},
        {"learning_allowed": True},
        {"live_learning_enabled": True},
        {"learning_mode": "LIVE"},
        {"deployment_status": "APPROVED"},
        {"total_feedback_records": -1},
    )

    for changes in invalid_feedback:

        v.rejects(
            f"Unsafe feedback rejected: {changes}",
            lambda changes=changes:
                FeedbackAnalyticsSummary(
                    **{
                        **expected,
                        **changes,
                    }
                ),
        )


def verify_distributions(v):

    result = service.aggregate_distribution(
        counts={
            "INSUFFICIENT_FUNDS": 50,
            "BANK_DOWNTIME": 30,
            "OTHER": 20,
        }
    )

    v.check(
        "Distribution total",
        result.total == 100,
    )

    v.check(
        "Distribution item count",
        len(result.items) == 3,
    )

    v.check(
        "Distribution ordering",
        result.items[0].category
        == "INSUFFICIENT_FUNDS",
    )

    v.check(
        "Distribution percentage",
        result.items[0].percentage
        == Decimal("50.00"),
    )

    empty = service.aggregate_distribution(
        counts={}
    )

    v.check(
        "Empty distribution",
        empty.total == 0
        and empty.items == (),
    )

    v.check(
        "Zero distribution has undefined percentage",
        service.aggregate_distribution(
            counts={"OTHER": 0}
        ).items[0].percentage is None,
    )

    v.rejects(
        "Negative distribution count rejected",
        lambda: service.aggregate_distribution(
            counts={"OTHER": -1}
        ),
    )

    v.rejects(
        "Empty category rejected",
        lambda: service.aggregate_distribution(
            counts={"": 10}
        ),
    )

    v.rejects(
        "Incorrect distribution total rejected",
        lambda: AnalyticsDistribution(
            total=101,
            items=result.items,
        ),
    )

    v.rejects(
        "Duplicate distribution category rejected",
        lambda: AnalyticsDistribution(
            total=100,
            items=(
                result.items[0],
                result.items[0],
            ),
        ),
    )

    v.rejects(
        "Incorrect distribution percentage rejected",
        lambda: AnalyticsDistribution(
            total=100,
            items=(
                AnalyticsDistributionItem(
                    category="OTHER",
                    count=100,
                    percentage=Decimal("50"),
                ),
            ),
        ),
    )

    v.check(
        "Distribution JSON round-trip",
        AnalyticsDistribution.model_validate_json(
            result.model_dump_json()
        ) == result,
    )


def verify_time_series(v):

    start = datetime(
        2026, 1, 1,
        tzinfo=timezone.utc,
    )

    payload = {
        "bucket_start": start,
        "bucket_end": start + timedelta(days=1),
        "total_payments": 100,
        "successful_payments": 80,
        "failed_payments": 15,
    }

    point = AnalyticsTimeSeriesPoint(
        **payload
    )

    v.check(
        "Valid time-series point",
        point.total_payments == 100,
    )

    invalid_points = (
        {"bucket_end": start},
        {"bucket_start": start.replace(tzinfo=None)},
        {"total_payments": -1},
        {"successful_payments": 90},
        {"failed_payments": -1},
    )

    for changes in invalid_points:

        v.rejects(
            f"Invalid time-series point: {changes}",
            lambda changes=changes:
                AnalyticsTimeSeriesPoint(
                    **{
                        **payload,
                        **changes,
                    }
                ),
        )


def verify_dashboard(v):

    request = AnalyticsRequest()

    payments = service.aggregate_payments(
        total_payments=1000,
        successful_payments=800,
        failed_payments=150,
    )

    revenue = service.aggregate_revenue(
        successful_payment_amounts=[8000000],
        failed_payment_amounts=[1500000],
        outstanding_order_amounts=[500000],
    )

    failures = service.aggregate_failures(
        failed_payments=150,
        diagnosed_failures=120,
    )

    predictions = service.aggregate_predictions(
        total_predictions=120,
        confidence_scores=[0.8, 0.9, 1.0],
    )

    decisions = service.aggregate_decisions(
        total_recovery_decisions=100,
        latency_values_ms=[10, 20, 30],
    )

    executions = service.aggregate_executions(
        blocked_executions=60,
        stopped_executions=40,
    )

    outcomes = service.aggregate_outcomes(
        blocked_outcomes=60,
        stopped_outcomes=40,
    )

    feedback = service.aggregate_feedback(
        total_feedback_records=100
    )

    dashboard = service.build_dashboard(
        request=request,
        payments=payments,
        revenue=revenue,
        failures=failures,
        predictions=predictions,
        decisions=decisions,
        executions=executions,
        outcomes=outcomes,
        feedback=feedback,
        source="CONTROLLED_TEST",
    )

    v.check(
        "Dashboard schema created",
        isinstance(
            dashboard,
            AnalyticsDashboardResponse,
        ),
    )

    v.check(
        "Dashboard controlled test source",
        dashboard.metadata.source
        == "CONTROLLED_TEST",
    )

    sections = {
        "payments": payments,
        "revenue": revenue,
        "failures": failures,
        "predictions": predictions,
        "decisions": decisions,
        "executions": executions,
        "outcomes": outcomes,
        "feedback": feedback,
    }

    for field, value in sections.items():

        v.check(
            f"Dashboard section: {field}",
            getattr(dashboard, field) == value,
        )

    expected_metadata = {
        "schema_version": "1.0.0",
        "currency": "INR",
        "timezone": "UTC",
        "read_only": True,
        "simulation_only": True,
        "execution_authorized": False,
        "live_learning_enabled": False,
        "deployment_status": "NOT_APPROVED",
    }

    for field, value in expected_metadata.items():

        v.check(
            f"Dashboard metadata: {field}",
            getattr(dashboard.metadata, field)
            == value,
        )

    v.check(
        "Dashboard reporting period preserved",
        dashboard.metadata.date_range
        == request.date_range,
    )

    v.check(
        "Dashboard JSON round-trip",
        AnalyticsDashboardResponse.model_validate_json(
            dashboard.model_dump_json()
        ) == dashboard,
    )

    v.check(
        "Dashboard recovery success rate is undefined",
        dashboard.outcomes.recovery_success_rate
        is None,
    )

    v.check(
        "Dashboard recovered revenue remains zero",
        dashboard.revenue.verified_recovered_amount_paise
        == 0,
    )

    v.rejects(
        "Dashboard inconsistent failure totals rejected",
        lambda: AnalyticsDashboardResponse(
            metadata=dashboard.metadata,
            **{
                **sections,
                "failures": service.aggregate_failures(
                    failed_payments=100,
                    diagnosed_failures=80,
                ),
            },
        ),
    )

    v.rejects(
        "Invalid metadata source rejected",
        lambda: service.build_metadata(
            date_range=request.date_range,
            source="UNKNOWN",
        ),
    )

    v.rejects(
        "Unsafe metadata rejected",
        lambda: AnalyticsMetadata(
            source="CONTROLLED_TEST",
            date_range=request.date_range,
            live_learning_enabled=True,
        ),
    )

    v.rejects(
        "Naive metadata timestamp rejected",
        lambda: AnalyticsMetadata(
            source="CONTROLLED_TEST",
            date_range=request.date_range,
            generated_at=datetime(2026, 1, 1),
        ),
    )

    v.rejects(
        "Dashboard is immutable",
        lambda: setattr(
            dashboard,
            "payments",
            None,
        ),
    )

    print("\nCONTROLLED ANALYTICS DASHBOARD")

    print("-" * 65)

    print(
        dashboard.model_dump_json(
            indent=2
        )
    )


def main():

    verification = Verification()

    print(
        "ANALYTICS AGGREGATION VERIFICATION\n"
    )

    try:

        verify_requests(verification)

        verify_metrics(verification)

        verify_payments(verification)

        verify_revenue(verification)

        verify_failures(verification)

        verify_predictions(verification)

        verify_decisions(verification)

        verify_recovery(verification)

        verify_distributions(verification)

        verify_time_series(verification)

        verify_dashboard(verification)

    except Exception as exc:

        verification.check(
            f"Unexpected verification error: {exc}",
            False,
        )

    return verification.finish()


if __name__ == "__main__":

    raise SystemExit(main())