"""Verify analytics policies, metric definitions and calculations."""

from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from itertools import product

from app.core.analytics_policy import (
    AnalyticsPolicy,
    analytics_policy,
    SUPPORTED_INTERVALS,
    SUPPORTED_REPORT_FORMATS,
    SUPPORTED_REPORT_TYPES,
)

from app.core.analytics_metrics import (
    MetricCategory,
    MetricUnit,
    METRIC_DEFINITIONS,
    METRIC_REGISTRY,
    get_metric_definition,
    get_metrics_by_category,
    get_metric_keys,
)

from app.services.analytics_calculation_service import (
    analytics_calculation_service,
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

        except (
            ValueError,
            TypeError,
            AttributeError,
            FrozenInstanceError,
        ):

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

        print("ANALYTICS ARCHITECTURE VERIFICATION")

        print("=" * 65)

        print(f"Total checks  : {total}")

        print(f"Passed        : {self.passed}")

        print(f"Failed        : {self.failed}")

        print(
            "Status        : "
            + ("PASSED" if self.failed == 0 else "FAILED")
        )

        return 0 if self.failed == 0 else 1


def verify_policy(v):

    policy = analytics_policy

    expected = {
        "enabled": True,
        "read_only": True,
        "cache_enabled": True,
        "cache_ttl": 300,
        "default_report_days": 30,
        "max_report_days": 366,
        "default_report_limit": 100,
        "max_report_limit": 1000,
        "max_report_offset": 100000,
        "percentage_precision": 2,
        "default_currency": "INR",
        "default_timezone": "UTC",
        "verified_recovery_required": True,
        "verified_attribution_required": True,
        "include_simulated_recovery": False,
        "include_blocked_recovery": False,
        "live_learning_allowed": False,
        "deployment_status": "NOT_APPROVED",
    }

    for field, value in expected.items():

        v.check(
            f"Policy: {field}",
            getattr(policy, field) == value,
        )

    invalid_policies = (
        {"read_only": False},
        {"verified_recovery_required": False},
        {"verified_attribution_required": False},
        {"include_simulated_recovery": True},
        {"include_blocked_recovery": True},
        {"live_learning_allowed": True},
        {"deployment_status": "APPROVED"},
        {"cache_ttl": 0},
        {"cache_ttl": True},
        {"default_report_days": 0},
        {"max_report_days": 367},
        {"default_report_limit": 0},
        {"max_report_limit": 1001},
        {"max_report_offset": -1},
        {"percentage_precision": 7},
        {"default_currency": "USD"},
        {"default_timezone": "INVALID"},
    )

    for changes in invalid_policies:

        v.rejects(
            f"Invalid policy rejected: {changes}",
            lambda changes=changes: replace(
                policy,
                **changes,
            ),
        )

    v.rejects(
        "Analytics policy is immutable",
        lambda: setattr(policy, "read_only", False),
    )

    v.check(
        "Default policy is reproducible",
        AnalyticsPolicy() == policy,
    )


def verify_reporting(v):

    policy = analytics_policy

    start = datetime(
        2026, 1, 1,
        tzinfo=timezone.utc,
    )

    for days in (1, 30, 366):

        policy.validate_date_range(
            start,
            start + timedelta(days=days),
        )

        v.check(f"Valid reporting period: {days} days", True)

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
            f"Invalid date range {index}",
            lambda begin=begin, end=end:
                policy.validate_date_range(begin, end),
        )

    for limit, offset in (
        (1, 0),
        (100, 100),
        (1000, 100000),
    ):

        policy.validate_pagination(limit, offset)

        v.check(
            f"Valid pagination: {limit}, {offset}",
            True,
        )

    for limit, offset in (
        (0, 0),
        (1001, 0),
        (100, -1),
        (100, 100001),
        (True, 0),
        (100, False),
        (1.5, 0),
        (100, 1.5),
    ):

        v.rejects(
            f"Invalid pagination: {limit}, {offset}",
            lambda limit=limit, offset=offset:
                policy.validate_pagination(limit, offset),
        )

    for interval in SUPPORTED_INTERVALS:

        policy.validate_interval(interval)

        v.check(f"Supported interval: {interval}", True)

    for report_format in SUPPORTED_REPORT_FORMATS:

        policy.validate_report_format(report_format)

        v.check(
            f"Supported report format: {report_format}",
            True,
        )

    for report_type in SUPPORTED_REPORT_TYPES:

        policy.validate_report_type(report_type)

        v.check(
            f"Supported report type: {report_type}",
            True,
        )

    v.rejects(
        "Unsupported interval rejected",
        lambda: policy.validate_interval("year"),
    )

    v.rejects(
        "Unsupported format rejected",
        lambda: policy.validate_report_format("exe"),
    )

    v.rejects(
        "Unsupported report type rejected",
        lambda: policy.validate_report_type("unknown"),
    )


def verify_registry(v):

    keys = get_metric_keys()

    v.check(
        "Exactly 28 registered metrics",
        len(keys) == 28,
    )

    v.check(
        "Metric identifiers are unique",
        len(keys) == len(set(keys)),
    )

    v.check(
        "Registry and definitions have equal size",
        len(METRIC_REGISTRY) == len(METRIC_DEFINITIONS),
    )

    for metric in METRIC_DEFINITIONS:

        v.check(
            f"Registered metric: {metric.key}",
            get_metric_definition(metric.key) == metric,
        )

        v.check(
            f"Valid metric definition: {metric.key}",
            bool(metric.label)
            and bool(metric.description)
            and bool(metric.formula)
            and isinstance(metric.category, MetricCategory)
            and isinstance(metric.unit, MetricUnit)
            and type(metric.nullable) is bool,
        )

    for category in MetricCategory:

        metrics = get_metrics_by_category(category)

        v.check(
            f"Metric category: {category.value}",
            bool(metrics)
            and all(
                metric.category == category
                for metric in metrics
            ),
        )

    v.rejects(
        "Unknown metric rejected",
        lambda: get_metric_definition("unknown"),
    )

    v.rejects(
        "Unknown category rejected",
        lambda: get_metrics_by_category("unknown"),
    )

    v.rejects(
        "Metric registry is immutable",
        lambda: METRIC_REGISTRY.__setitem__(
            "invalid",
            None,
        ),
    )

    v.rejects(
        "Metric definition is immutable",
        lambda: setattr(
            METRIC_DEFINITIONS[0],
            "label",
            "Modified",
        ),
    )

    v.check(
        "Recovery success rate supports missing evidence",
        get_metric_definition(
            "recovery_success_rate"
        ).nullable,
    )


def verify_calculations(v):

    service = analytics_calculation_service

    percentage_cases = (
        (85, 100, Decimal("85.00")),
        (15, 100, Decimal("15.00")),
        (1, 3, Decimal("33.33")),
        (2, 3, Decimal("66.67")),
        (0, 100, Decimal("0.00")),
        (100, 100, Decimal("100.00")),
        (0, 0, None),
    )

    for numerator, denominator, expected in percentage_cases:

        v.check(
            f"Percentage: {numerator}/{denominator}",
            service.percentage(
                numerator,
                denominator,
            ) == expected,
        )

    for numerator, denominator in (
        (-1, 10),
        (1, -10),
        (11, 10),
        (1, 0),
        (True, 10),
        (1, False),
        (1.5, 10),
    ):

        v.rejects(
            f"Invalid percentage: {numerator}/{denominator}",
            lambda numerator=numerator, denominator=denominator:
                service.percentage(numerator, denominator),
        )

    for value in (
        -1,
        True,
        1.5,
        "100",
        None,
    ):

        v.rejects(
            f"Invalid count: {value!r}",
            lambda value=value:
                service.validate_count(value),
        )

        v.rejects(
            f"Invalid amount: {value!r}",
            lambda value=value:
                service.validate_amount(value),
        )

    for value in (
        float("nan"),
        float("inf"),
        float("-inf"),
        -1,
        True,
        "10",
        None,
    ):

        v.rejects(
            f"Invalid numeric value: {value!r}",
            lambda value=value:
                service.validate_numeric(value),
        )

    v.check(
        "Average calculation",
        service.average([10, 20, 30])
        == Decimal("20.00"),
    )

    v.check(
        "Empty average returns None",
        service.average([]) is None,
    )

    v.check(
        "Decimal rounding",
        service.average(
            [Decimal("1.005")]
        ) == Decimal("1.01"),
    )

    v.check(
        "Average prediction confidence",
        service.average_confidence(
            [0.8, 0.9, 1.0]
        ) == Decimal("0.9000"),
    )

    v.check(
        "Empty confidence returns None",
        service.average_confidence([]) is None,
    )

    v.rejects(
        "Confidence above one rejected",
        lambda: service.average_confidence([1.1]),
    )

    v.rejects(
        "Negative confidence rejected",
        lambda: service.average_confidence([-0.1]),
    )

    v.rejects(
        "Invalid average precision rejected",
        lambda: service.average([], precision=-1),
    )

    v.check(
        "Integer monetary aggregation",
        service.sum_amounts(
            [10000, 25000, 15000]
        ) == 50000,
    )

    v.check(
        "Empty monetary aggregation",
        service.sum_amounts([]) == 0,
    )

    v.check(
        "Paise to rupees conversion",
        service.paise_to_rupees(12345)
        == Decimal("123.45"),
    )

    v.check(
        "Zero monetary conversion",
        service.paise_to_rupees(0)
        == Decimal("0.00"),
    )

    summary = service.payment_summary(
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

    for key, value in expected.items():

        v.check(
            f"Payment summary: {key}",
            summary[key] == value,
        )

    empty = service.payment_summary(
        total_payments=0,
        successful_payments=0,
        failed_payments=0,
    )

    v.check(
        "Empty payment success rate is undefined",
        empty["payment_success_rate"] is None,
    )

    v.check(
        "Empty payment failure rate is undefined",
        empty["payment_failure_rate"] is None,
    )

    v.rejects(
        "Inconsistent payment totals rejected",
        lambda: service.payment_summary(
            total_payments=100,
            successful_payments=80,
            failed_payments=30,
        ),
    )

    recovery = service.recovery_summary(
        verified_successful_recoveries=8,
        verified_failed_recoveries=2,
    )

    v.check(
        "Verified terminal outcome count",
        recovery["verified_terminal_outcomes"] == 10,
    )

    v.check(
        "Verified recovery success rate",
        recovery["recovery_success_rate"]
        == Decimal("80.00"),
    )

    recovery = service.recovery_summary(
        verified_successful_recoveries=0,
        verified_failed_recoveries=0,
    )

    v.check(
        "No verified recovery evidence returns None",
        recovery["recovery_success_rate"] is None,
    )

    distribution = service.distribution(
        {
            "INSUFFICIENT_FUNDS": 50,
            "BANK_DOWNTIME": 30,
            "OTHER": 20,
        }
    )

    v.check(
        "Distribution total",
        distribution["total"] == 100,
    )

    v.check(
        "Distribution category ordering",
        distribution["items"][0]["category"]
        == "INSUFFICIENT_FUNDS",
    )

    v.check(
        "Distribution percentage",
        distribution["items"][0]["percentage"]
        == Decimal("50.00"),
    )

    v.check(
        "Empty distribution",
        service.distribution({})
        == {"total": 0, "items": []},
    )

    v.check(
        "Zero-count distribution percentage",
        service.distribution(
            {"OTHER": 0}
        )["items"][0]["percentage"] is None,
    )

    v.rejects(
        "Invalid distribution count rejected",
        lambda: service.distribution({"OTHER": -1}),
    )

    v.rejects(
        "Empty distribution category rejected",
        lambda: service.distribution({"": 10}),
    )


def verify_recovery_protection(v):

    service = analytics_calculation_service

    sources = (
        "DATABASE",
        "CONTROLLED_SIMULATION",
    )

    statuses = (
        "SUCCESS",
        "FAILED",
        "BLOCKED",
        "STOPPED",
        "SIMULATED",
        "PENDING",
        "UNKNOWN",
    )

    cases = 0

    correct = 0

    revenue_correct = 0

    for source, status in product(sources, statuses):

        for flags in product(
            (False, True),
            repeat=5,
        ):

            (
                verified,
                attributed,
                authorized,
                performed,
                simulated,
            ) = flags

            arguments = {
                "outcome_source": source,
                "outcome_status": status,
                "outcome_verified": verified,
                "attribution_verified": attributed,
                "execution_authorized": authorized,
                "execution_performed": performed,
                "simulation_only": simulated,
            }

            expected = (
                source == "DATABASE"
                and status in {"SUCCESS", "FAILED"}
                and flags == (
                    True,
                    True,
                    True,
                    True,
                    False,
                )
            )

            result = service.is_verified_recovery(
                **arguments
            )

            amount = service.verified_recovered_amount(
                recovered_amount_paise=50000,
                **arguments,
            )

            expected_amount = (
                50000
                if expected and status == "SUCCESS"
                else 0
            )

            cases += 1

            if result == expected:
                correct += 1

            if amount == expected_amount:
                revenue_correct += 1

    v.check(
        f"Recovery eligibility matrix: {correct}/{cases}",
        correct == cases,
    )

    v.check(
        f"Recovered revenue protection: {revenue_correct}/{cases}",
        revenue_correct == cases,
    )

    arguments = {
        "outcome_source": "DATABASE",
        "outcome_status": "SUCCESS",
        "outcome_verified": True,
        "attribution_verified": True,
        "execution_authorized": True,
        "execution_performed": True,
        "simulation_only": False,
    }

    v.rejects(
        "Invalid recovery flag rejected",
        lambda: service.is_verified_recovery(
            **{
                **arguments,
                "outcome_verified": 1,
            }
        ),
    )

    v.rejects(
        "Negative recovered amount rejected",
        lambda: service.verified_recovered_amount(
            recovered_amount_paise=-1,
            **arguments,
        ),
    )

    v.check(
        "Current protected recovery produces zero revenue",
        service.verified_recovered_amount(
            recovered_amount_paise=50000,
            outcome_source="DATABASE",
            outcome_status="STOPPED",
            outcome_verified=False,
            attribution_verified=False,
            execution_authorized=False,
            execution_performed=False,
            simulation_only=True,
        ) == 0,
    )


def main():

    verification = Verification()

    print("ANALYTICS ARCHITECTURE VERIFICATION\n")

    try:

        verify_policy(verification)

        verify_reporting(verification)

        verify_registry(verification)

        verify_calculations(verification)

        verify_recovery_protection(verification)

    except Exception as exc:

        verification.check(
            f"Unexpected verification error: {exc}",
            False,
        )

    return verification.finish()


if __name__ == "__main__":

    raise SystemExit(main())