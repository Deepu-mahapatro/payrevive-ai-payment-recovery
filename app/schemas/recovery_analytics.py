"""Validated recovery decision and execution analytics."""

from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from app.schemas.analytics import (
    AnalyticsBaseModel,
    AnalyticsMetadata,
    AnalyticsDistribution,
    RecoveryDecisionAnalyticsSummary,
    RecoveryExecutionAnalyticsSummary,
    Count,
)


class RecoverySafetySummary(AnalyticsBaseModel):

    simulation_only_decisions: Count

    simulation_only_executions: Count

    authorized_decisions: Literal[0] = 0

    authorized_executions: Literal[0] = 0

    performed_executions: Literal[0] = 0

    gateway_calls: Literal[0] = 0

    customer_contacts: Literal[0] = 0

    payment_links_created: Literal[0] = 0

    learning_allowed: Literal[False] = False

    deployment_status: Literal[
        "NOT_APPROVED"
    ] = "NOT_APPROVED"


class RecoveryAnalyticsResponse(AnalyticsBaseModel):

    metadata: AnalyticsMetadata

    decisions: RecoveryDecisionAnalyticsSummary

    executions: RecoveryExecutionAnalyticsSummary

    safety: RecoverySafetySummary

    decision_status_distribution: AnalyticsDistribution

    decision_action_distribution: AnalyticsDistribution

    selection_method_distribution: AnalyticsDistribution

    decision_eligibility_distribution: AnalyticsDistribution

    execution_status_distribution: AnalyticsDistribution

    execution_selected_action_distribution: AnalyticsDistribution

    execution_effective_action_distribution: AnalyticsDistribution

    execution_operation_distribution: AnalyticsDistribution

    blocking_reason_distribution: AnalyticsDistribution

    manual_review_decisions: Count

    manual_review_executions: Count

    changed_execution_actions: Count

    execution_latency_sample_count: Count

    average_execution_latency_ms: Decimal | None = Field(
        default=None,
        ge=0,
    )

    reporting_basis: Literal[
        "INDEPENDENT_RECORD_CREATION_DATE"
    ] = "INDEPENDENT_RECORD_CREATION_DATE"

    @model_validator(mode="after")
    def validate_totals(self):

        decision_total = (
            self.decisions.total_recovery_decisions
        )

        execution_total = (
            self.executions.total_recovery_executions
        )

        decision_distributions = (
            self.decision_status_distribution,
            self.decision_action_distribution,
            self.selection_method_distribution,
            self.decision_eligibility_distribution,
        )

        execution_distributions = (
            self.execution_status_distribution,
            self.execution_selected_action_distribution,
            self.execution_effective_action_distribution,
            self.execution_operation_distribution,
        )

        for distribution in decision_distributions:

            if distribution.total != decision_total:
                raise ValueError(
                    "Decision distribution mismatch."
                )

        for distribution in execution_distributions:

            if distribution.total != execution_total:
                raise ValueError(
                    "Execution distribution mismatch."
                )

        if self.manual_review_decisions > decision_total:
            raise ValueError("Invalid decision review count.")

        if self.manual_review_executions > execution_total:
            raise ValueError("Invalid execution review count.")

        if self.changed_execution_actions > execution_total:
            raise ValueError("Invalid changed action count.")

        if self.execution_latency_sample_count > execution_total:
            raise ValueError("Invalid latency sample count.")

        if (
            self.execution_latency_sample_count == 0
        ) != (
            self.average_execution_latency_ms is None
        ):
            raise ValueError("Invalid execution latency evidence.")

        if (
            self.safety.simulation_only_decisions
            != decision_total
        ):
            raise ValueError("Unsafe decision records.")

        if (
            self.safety.simulation_only_executions
            != execution_total
        ):
            raise ValueError("Unsafe execution records.")

        for item in self.blocking_reason_distribution.items:

            if item.count > execution_total:
                raise ValueError("Invalid blocking reason count.")

        return self