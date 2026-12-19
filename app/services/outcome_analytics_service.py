"""Aggregate recovery outcomes, feedback and learning evidence."""

from collections import Counter

from app.db.session import AsyncSessionLocal

from app.schemas.analytics import AnalyticsRequest

from app.schemas.outcome_analytics import (
    OutcomeAnalyticsResponse,
    OutcomeSafetySummary,
    LearningAnalyticsSummary,
)

from app.repositories.outcome_analytics_repository import (
    OutcomeAnalyticsRepository,
)

from app.services.analytics_aggregation_service import (
    analytics_aggregation_service,
)

from app.services.analytics_calculation_service import (
    analytics_calculation_service,
)


class OutcomeAnalyticsService:

    def __init__(self):

        self.aggregation = analytics_aggregation_service

        self.calculator = analytics_calculation_service

    @staticmethod
    def validate_unique(rows, field):

        identifiers = [

            row[field]

            for row in rows
        ]

        if any(value is None for value in identifiers):

            raise ValueError(
                f"Missing identity: {field}"
            )

        if len(identifiers) != len(set(identifiers)):

            raise ValueError(
                f"Duplicate identity: {field}"
            )

    @staticmethod
    def validate_zero(value, field):

        if type(value) is not int or value != 0:

            raise ValueError(
                f"Unexpected nonzero value: {field}"
            )

    def validate_safety(self, row):

        if row["simulation_only"] is not True:

            raise ValueError(
                "Non-simulation record detected."
            )

        false_fields = (

            "outcome_verified",

            "attribution_verified",

            "execution_authorized",

            "execution_performed",

            "learning_allowed",

            "feedback_expected",

            "posterior_updated",
        )

        for field in false_fields:

            if row[field] is not False:

                raise ValueError(
                    f"Unsafe record flag: {field}"
                )

        if row["learning_mode"] != "DISABLED":

            raise ValueError(
                "Unexpected learning mode."
            )

        if row["deployment_status"] != "NOT_APPROVED":

            raise ValueError(
                "Unexpected deployment status."
            )

        if row["reward"] is not None:

            raise ValueError(
                "Unexpected assigned reward."
            )

        self.validate_zero(

            row["recovered_amount_paise"],

            "recovered_amount_paise",
        )

    @staticmethod
    def category(value):

        if not isinstance(value, str):

            raise ValueError(
                "Invalid analytics category."
            )

        value = value.strip()

        if not value:

            raise ValueError(
                "Empty analytics category."
            )

        return value

    def validate_reasons(self, reasons):

        if not isinstance(reasons, list) or not reasons:

            raise ValueError(
                "Missing record reasons."
            )

        return {

            self.category(reason)

            for reason in reasons
        }

    def validate_outcomes(self, outcomes):

        for field in (

            "id",

            "execution_id",

            "decision_id",

            "payment_id",
        ):

            self.validate_unique(
                outcomes,
                field,
            )

        for row in outcomes:

            self.validate_safety(row)

            if row["outcome_source"] != "DATABASE":

                raise ValueError(
                    "Invalid outcome source."
                )

            if row["outcome_status"] not in (

                "BLOCKED",

                "STOPPED",
            ):

                raise ValueError(
                    "Unsupported outcome status."
                )

            if row["feedback_status"] != "NOT_ELIGIBLE":

                raise ValueError(
                    "Unexpected outcome feedback status."
                )

            if row["effective_action"] not in (

                "MANUAL_REVIEW",

                "STOP_RETRY",
            ):

                raise ValueError(
                    "Unsafe effective action."
                )

            observation = row["observation"]

            if not isinstance(observation, dict):

                raise ValueError(
                    "Invalid payment observation."
                )

            for field in (

                "payment_status",

                "order_status",
            ):

                if field not in observation:

                    raise ValueError(
                        f"Missing observation field: {field}"
                    )

                value = observation[field]

                if value is not None:

                    self.category(value)

            self.validate_reasons(
                row["reasons"]
            )

    def validate_feedback(
        self,
        feedback,
        outcome_ids,
    ):

        self.validate_unique(
            feedback,
            "id",
        )

        self.validate_unique(
            feedback,
            "outcome_id",
        )

        for row in feedback:

            self.validate_safety(row)

            if row["outcome_id"] not in outcome_ids:

                raise ValueError(
                    "Feedback outside outcome cohort."
                )

            if row["feedback_status"] != "NOT_ELIGIBLE":

                raise ValueError(
                    "Unexpected feedback status."
                )

            if row["reward_assigned"] is not False:

                raise ValueError(
                    "Unexpected reward assignment."
                )

            if row["reward_eligible"] is not False:

                raise ValueError(
                    "Unexpected reward eligibility."
                )

            self.validate_zero(

                row["alpha_increment"],

                "alpha_increment",
            )

            self.validate_zero(

                row["beta_increment"],

                "beta_increment",
            )

            self.validate_reasons(
                row["reasons"]
            )

    def distribution(self, rows, field):

        counts = Counter(

            self.category(row[field])

            for row in rows
        )

        return self.aggregation.aggregate_distribution(

            counts=dict(counts)
        )

    def reason_distribution(self, rows):

        counts = Counter()

        for row in rows:

            reasons = self.validate_reasons(
                row["reasons"]
            )

            counts.update(reasons)

        return self.aggregation.aggregate_distribution(

            counts=dict(counts)
        )

    def observation_distribution(
        self,
        outcomes,
        field,
    ):

        counts = Counter()

        for row in outcomes:

            value = row["observation"][field]

            category = (

                "UNAVAILABLE"

                if value is None

                else self.category(value)
            )

            counts[category] += 1

        return self.aggregation.aggregate_distribution(

            counts=dict(counts)
        )

    def build_response(
        self,
        *,
        request: AnalyticsRequest,
        data: dict,
        source: str,
    ) -> OutcomeAnalyticsResponse:

        outcomes = data["outcomes"]

        feedback = data["feedback"]

        self.validate_outcomes(outcomes)

        outcome_ids = {

            row["id"]

            for row in outcomes
        }

        self.validate_feedback(

            feedback,

            outcome_ids,
        )

        for row in outcomes:

            if (
                row["observation"].get("currency")
                != request.currency
            ):

                raise ValueError(
                    "Observation currency mismatch."
                )

        blocked = sum(

            row["outcome_status"] == "BLOCKED"

            for row in outcomes
        )

        stopped = sum(

            row["outcome_status"] == "STOPPED"

            for row in outcomes
        )

        outcome_total = len(outcomes)

        feedback_total = len(feedback)

        outcome_summary = (
            self.aggregation.aggregate_outcomes(

                blocked_outcomes=blocked,

                stopped_outcomes=stopped,
            )
        )

        feedback_summary = (
            self.aggregation.aggregate_feedback(

                total_feedback_records=feedback_total,
            )
        )

        learning = LearningAnalyticsSummary(

            total_feedback_records=feedback_total,

            ineligible_feedback_records=sum(

                row["reward_eligible"] is False

                for row in feedback
            ),
        )

        safety = OutcomeSafetySummary(

            simulation_only_outcomes=sum(

                row["simulation_only"] is True

                for row in outcomes
            ),

            simulation_only_feedback_records=sum(

                row["simulation_only"] is True

                for row in feedback
            ),
        )

        response = OutcomeAnalyticsResponse(

            metadata=self.aggregation.build_metadata(

                date_range=request.date_range,

                source=source,

                currency=request.currency,
            ),

            outcomes=outcome_summary,

            feedback=feedback_summary,

            learning=learning,

            safety=safety,

            outcome_status_distribution=(
                self.distribution(
                    outcomes,
                    "outcome_status",
                )
            ),

            selected_action_distribution=(
                self.distribution(
                    outcomes,
                    "selected_action",
                )
            ),

            effective_action_distribution=(
                self.distribution(
                    outcomes,
                    "effective_action",
                )
            ),

            feedback_status_distribution=(
                self.distribution(
                    feedback,
                    "feedback_status",
                )
            ),

            outcome_reason_distribution=(
                self.reason_distribution(
                    outcomes
                )
            ),

            feedback_reason_distribution=(
                self.reason_distribution(
                    feedback
                )
            ),

            observed_payment_status_distribution=(
                self.observation_distribution(

                    outcomes,

                    "payment_status",
                )
            ),

            observed_order_status_distribution=(
                self.observation_distribution(

                    outcomes,

                    "order_status",
                )
            ),

            outcomes_with_feedback=feedback_total,

            outcomes_without_feedback=(
                outcome_total - feedback_total
            ),

            feedback_coverage=(
                self.calculator.percentage(

                    feedback_total,

                    outcome_total,
                )
            ),
        )

        return OutcomeAnalyticsResponse.model_validate_json(

            response.model_dump_json()
        )

    async def get_analytics(
        self,
        *,
        request: AnalyticsRequest,
    ) -> OutcomeAnalyticsResponse:

        request = AnalyticsRequest.model_validate_json(

            request.model_dump_json()
        )

        async with AsyncSessionLocal() as session:

            repository = OutcomeAnalyticsRepository(
                session
            )

            data = await repository.collect(
                request
            )

        return self.build_response(

            request=request,

            data=data,

            source="DATABASE",
        )


outcome_analytics_service = OutcomeAnalyticsService()