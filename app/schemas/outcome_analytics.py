"""Validated recovery outcome, feedback and learning analytics."""

from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from app.schemas.analytics import (
    AnalyticsBaseModel,
    AnalyticsMetadata,
    AnalyticsDistribution,
    RecoveryOutcomeAnalyticsSummary,
    FeedbackAnalyticsSummary,
    Count,
)

from app.services.analytics_calculation_service import (
    analytics_calculation_service,
)


class LearningAnalyticsSummary(AnalyticsBaseModel):

    total_feedback_records: Count

    ineligible_feedback_records: Count

    eligible_feedback_records: Literal[0] = 0

    assigned_rewards: Literal[0] = 0

    alpha_increment: Literal[0] = 0

    beta_increment: Literal[0] = 0

    posterior_updates: Literal[0] = 0

    average_reward: None = None

    learning_allowed: Literal[False] = False

    live_learning_enabled: Literal[False] = False

    learning_mode: Literal["DISABLED"] = "DISABLED"

    deployment_status: Literal[
        "NOT_APPROVED"
    ] = "NOT_APPROVED"

    @model_validator(mode="after")
    def validate_learning(self):

        if (
            self.ineligible_feedback_records
            != self.total_feedback_records
        ):
            raise ValueError(
                "Feedback eligibility totals mismatch."
            )

        return self


class OutcomeSafetySummary(AnalyticsBaseModel):

    simulation_only_outcomes: Count

    simulation_only_feedback_records: Count

    verified_outcomes: Literal[0] = 0

    verified_attributions: Literal[0] = 0

    authorized_executions: Literal[0] = 0

    performed_executions: Literal[0] = 0

    verified_recovered_amount_paise: Literal[0] = 0


class OutcomeAnalyticsResponse(AnalyticsBaseModel):

    metadata: AnalyticsMetadata

    outcomes: RecoveryOutcomeAnalyticsSummary

    feedback: FeedbackAnalyticsSummary

    learning: LearningAnalyticsSummary

    safety: OutcomeSafetySummary

    outcome_status_distribution: AnalyticsDistribution

    selected_action_distribution: AnalyticsDistribution

    effective_action_distribution: AnalyticsDistribution

    feedback_status_distribution: AnalyticsDistribution

    outcome_reason_distribution: AnalyticsDistribution

    feedback_reason_distribution: AnalyticsDistribution

    observed_payment_status_distribution: AnalyticsDistribution

    observed_order_status_distribution: AnalyticsDistribution

    outcomes_with_feedback: Count

    outcomes_without_feedback: Count

    feedback_coverage: Decimal | None = Field(
        default=None,
        ge=0,
        le=100,
    )

    reporting_basis: Literal[
        "OUTCOME_CREATION_DATE_COHORT"
    ] = "OUTCOME_CREATION_DATE_COHORT"

    @model_validator(mode="after")
    def validate_totals(self):

        outcome_total = (
            self.outcomes.total_recovery_outcomes
        )

        feedback_total = (
            self.feedback.total_feedback_records
        )

        outcome_distributions = (
            self.outcome_status_distribution,
            self.selected_action_distribution,
            self.effective_action_distribution,
            self.observed_payment_status_distribution,
            self.observed_order_status_distribution,
        )

        for distribution in outcome_distributions:

            if distribution.total != outcome_total:

                raise ValueError(
                    "Outcome distribution mismatch."
                )

        if (
            self.feedback_status_distribution.total
            != feedback_total
        ):
            raise ValueError(
                "Feedback distribution mismatch."
            )

        if (
            self.outcomes_with_feedback
            + self.outcomes_without_feedback
            != outcome_total
        ):
            raise ValueError(
                "Outcome feedback coverage mismatch."
            )

        if self.outcomes_with_feedback != feedback_total:

            raise ValueError(
                "Feedback identity totals mismatch."
            )

        expected_coverage = (
            analytics_calculation_service.percentage(
                self.outcomes_with_feedback,
                outcome_total,
            )
        )

        if self.feedback_coverage != expected_coverage:

            raise ValueError(
                "Invalid feedback coverage."
            )

        if (
            self.learning.total_feedback_records
            != feedback_total
        ):
            raise ValueError(
                "Learning totals mismatch."
            )

        if (
            self.safety.simulation_only_outcomes
            != outcome_total
        ):
            raise ValueError(
                "Unsafe outcome records."
            )

        if (
            self.safety.simulation_only_feedback_records
            != feedback_total
        ):
            raise ValueError(
                "Unsafe feedback records."
            )

        for item in self.outcome_reason_distribution.items:

            if item.count > outcome_total:

                raise ValueError(
                    "Invalid outcome reason count."
                )

        for item in self.feedback_reason_distribution.items:

            if item.count > feedback_total:

                raise ValueError(
                    "Invalid feedback reason count."
                )

        return self