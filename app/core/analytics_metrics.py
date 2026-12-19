"""Canonical metric definitions for analytics and reporting."""

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final


class MetricCategory(StrEnum):

    PAYMENT = "payment"

    REVENUE = "revenue"

    FAILURE = "failure"

    PREDICTION = "prediction"

    RECOVERY_DECISION = "recovery_decision"

    RECOVERY_EXECUTION = "recovery_execution"

    RECOVERY_OUTCOME = "recovery_outcome"

    FEEDBACK = "feedback"

    LEARNING = "learning"


class MetricUnit(StrEnum):

    COUNT = "count"

    PERCENTAGE = "percentage"

    PAISE = "paise"

    MILLISECONDS = "milliseconds"

    SCORE = "score"


@dataclass(frozen=True, slots=True)
class MetricDefinition:

    key: str

    label: str

    category: MetricCategory

    unit: MetricUnit

    description: str

    formula: str

    nullable: bool = False


METRIC_DEFINITIONS: Final[tuple[MetricDefinition, ...]] = (

    MetricDefinition(
        "total_payments",
        "Total Payments",
        MetricCategory.PAYMENT,
        MetricUnit.COUNT,
        "Number of distinct payment records in scope.",
        "COUNT(DISTINCT payment_id)",
    ),

    MetricDefinition(
        "successful_payments",
        "Successful Payments",
        MetricCategory.PAYMENT,
        MetricUnit.COUNT,
        "Number of captured payments.",
        "COUNT(captured payments)",
    ),

    MetricDefinition(
        "failed_payments",
        "Failed Payments",
        MetricCategory.PAYMENT,
        MetricUnit.COUNT,
        "Number of payments with failed status.",
        "COUNT(failed payments)",
    ),

    MetricDefinition(
        "other_payments",
        "Other Payments",
        MetricCategory.PAYMENT,
        MetricUnit.COUNT,
        "Payments outside successful and failed categories.",
        "total_payments - successful_payments - failed_payments",
    ),

    MetricDefinition(
        "payment_success_rate",
        "Payment Success Rate",
        MetricCategory.PAYMENT,
        MetricUnit.PERCENTAGE,
        "Successful payments as a share of all payments.",
        "successful_payments / total_payments * 100",
        True,
    ),

    MetricDefinition(
        "payment_failure_rate",
        "Payment Failure Rate",
        MetricCategory.PAYMENT,
        MetricUnit.PERCENTAGE,
        "Failed payments as a share of all payments.",
        "failed_payments / total_payments * 100",
        True,
    ),

    MetricDefinition(
        "total_orders",
        "Total Orders",
        MetricCategory.PAYMENT,
        MetricUnit.COUNT,
        "Number of distinct orders in scope.",
        "COUNT(DISTINCT order_id)",
    ),

    MetricDefinition(
        "successful_payment_value_paise",
        "Successful Payment Value",
        MetricCategory.REVENUE,
        MetricUnit.PAISE,
        "Gross value of captured payments.",
        "SUM(captured payment amounts)",
    ),

    MetricDefinition(
        "failed_payment_value_paise",
        "Failed Payment Value",
        MetricCategory.REVENUE,
        MetricUnit.PAISE,
        "Gross attempted value of failed payments.",
        "SUM(failed payment amounts)",
    ),

    MetricDefinition(
        "outstanding_amount_paise",
        "Outstanding Amount",
        MetricCategory.REVENUE,
        MetricUnit.PAISE,
        "Outstanding balance across distinct orders.",
        "SUM(amount_due per distinct order)",
    ),

    MetricDefinition(
        "verified_recovered_amount_paise",
        "Verified Recovered Amount",
        MetricCategory.REVENUE,
        MetricUnit.PAISE,
        "Recovery value supported by verified attribution.",
        "SUM(verified attributed recovered amounts)",
    ),

    MetricDefinition(
        "diagnosed_failures",
        "Diagnosed Failures",
        MetricCategory.FAILURE,
        MetricUnit.COUNT,
        "Distinct failed payments with stored diagnosis.",
        "COUNT(DISTINCT diagnosed failed payment_id)",
    ),

    MetricDefinition(
        "diagnosis_coverage",
        "Diagnosis Coverage",
        MetricCategory.FAILURE,
        MetricUnit.PERCENTAGE,
        "Share of failed payments with diagnosis.",
        "diagnosed_failures / failed_payments * 100",
        True,
    ),

    MetricDefinition(
        "total_predictions",
        "Total Predictions",
        MetricCategory.PREDICTION,
        MetricUnit.COUNT,
        "Number of persisted prediction records.",
        "COUNT(prediction records)",
    ),

    MetricDefinition(
        "average_prediction_confidence",
        "Average Prediction Confidence",
        MetricCategory.PREDICTION,
        MetricUnit.SCORE,
        "Mean prediction confidence between zero and one.",
        "AVG(valid prediction confidence)",
        True,
    ),

    MetricDefinition(
        "total_recovery_decisions",
        "Recovery Decisions",
        MetricCategory.RECOVERY_DECISION,
        MetricUnit.COUNT,
        "Number of stored recovery decisions.",
        "COUNT(recovery decisions)",
    ),

    MetricDefinition(
        "average_decision_latency_ms",
        "Average Decision Latency",
        MetricCategory.RECOVERY_DECISION,
        MetricUnit.MILLISECONDS,
        "Mean recovery decision latency.",
        "AVG(valid decision latency)",
        True,
    ),

    MetricDefinition(
        "total_recovery_executions",
        "Recovery Executions",
        MetricCategory.RECOVERY_EXECUTION,
        MetricUnit.COUNT,
        "Number of stored execution records.",
        "COUNT(recovery executions)",
    ),

    MetricDefinition(
        "blocked_executions",
        "Blocked Executions",
        MetricCategory.RECOVERY_EXECUTION,
        MetricUnit.COUNT,
        "Execution records classified as blocked.",
        "COUNT(BLOCKED executions)",
    ),

    MetricDefinition(
        "stopped_executions",
        "Stopped Executions",
        MetricCategory.RECOVERY_EXECUTION,
        MetricUnit.COUNT,
        "Execution records classified as stopped.",
        "COUNT(STOPPED executions)",
    ),

    MetricDefinition(
        "total_recovery_outcomes",
        "Recovery Outcomes",
        MetricCategory.RECOVERY_OUTCOME,
        MetricUnit.COUNT,
        "Number of persisted recovery outcomes.",
        "COUNT(recovery outcomes)",
    ),

    MetricDefinition(
        "verified_successful_recoveries",
        "Verified Successful Recoveries",
        MetricCategory.RECOVERY_OUTCOME,
        MetricUnit.COUNT,
        "Verified and attributed successful recoveries.",
        "COUNT(eligible verified SUCCESS outcomes)",
    ),

    MetricDefinition(
        "verified_failed_recoveries",
        "Verified Failed Recoveries",
        MetricCategory.RECOVERY_OUTCOME,
        MetricUnit.COUNT,
        "Verified and attributed unsuccessful recoveries.",
        "COUNT(eligible verified FAILED outcomes)",
    ),

    MetricDefinition(
        "recovery_success_rate",
        "Recovery Success Rate",
        MetricCategory.RECOVERY_OUTCOME,
        MetricUnit.PERCENTAGE,
        "Success rate among verified terminal recovery outcomes.",
        "verified_successes / verified_terminal_outcomes * 100",
        True,
    ),

    MetricDefinition(
        "total_feedback_records",
        "Feedback Records",
        MetricCategory.FEEDBACK,
        MetricUnit.COUNT,
        "Number of stored feedback records.",
        "COUNT(recovery feedback records)",
    ),

    MetricDefinition(
        "eligible_feedback_records",
        "Eligible Feedback",
        MetricCategory.FEEDBACK,
        MetricUnit.COUNT,
        "Number of feedback records eligible for reward.",
        "COUNT(reward_eligible feedback)",
    ),

    MetricDefinition(
        "assigned_rewards",
        "Assigned Rewards",
        MetricCategory.FEEDBACK,
        MetricUnit.COUNT,
        "Number of feedback records with assigned rewards.",
        "COUNT(reward_assigned feedback)",
    ),

    MetricDefinition(
        "posterior_updates",
        "Posterior Updates",
        MetricCategory.LEARNING,
        MetricUnit.COUNT,
        "Number of recorded production posterior updates.",
        "COUNT(posterior_updated feedback)",
    ),
)


METRIC_REGISTRY: Final = MappingProxyType(
    {
        metric.key: metric
        for metric in METRIC_DEFINITIONS
    }
)


def get_metric_definition(key: str) -> MetricDefinition:
    """Return a registered metric definition."""

    if key not in METRIC_REGISTRY:
        raise ValueError(f"Unknown analytics metric: {key}")

    return METRIC_REGISTRY[key]


def get_metrics_by_category(
    category: MetricCategory | str,
) -> tuple[MetricDefinition, ...]:
    """Return all metrics belonging to a category."""

    try:
        category = MetricCategory(category)

    except (ValueError, TypeError) as exc:
        raise ValueError("Unknown metric category.") from exc

    return tuple(
        metric
        for metric in METRIC_DEFINITIONS
        if metric.category == category
    )


def get_metric_keys() -> tuple[str, ...]:
    """Return all registered metric identifiers."""

    return tuple(METRIC_REGISTRY.keys())