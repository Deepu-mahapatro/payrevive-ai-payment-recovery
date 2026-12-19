"""Read recovery outcome and feedback analytics from PostgreSQL."""

from sqlalchemy import select, text

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.recovery_outcome import RecoveryOutcome

from app.db.models.recovery_feedback import RecoveryFeedback

from app.schemas.analytics import AnalyticsRequest


class OutcomeAnalyticsRepository:

    def __init__(self, session: AsyncSession):

        self.session = session

    @staticmethod
    def outcome_filters(request: AnalyticsRequest):

        return (

            RecoveryOutcome.currency
            == request.currency,

            RecoveryOutcome.created_at
            >= request.date_range.start,

            RecoveryOutcome.created_at
            < request.date_range.end,
        )

    async def get_outcomes(
        self,
        request: AnalyticsRequest,
    ) -> list[dict]:

        statement = (

            select(

                RecoveryOutcome.id,

                RecoveryOutcome.execution_id,

                RecoveryOutcome.decision_id,

                RecoveryOutcome.payment_id,

                RecoveryOutcome.outcome_source,

                RecoveryOutcome.outcome_status,

                RecoveryOutcome.feedback_status,

                RecoveryOutcome.selected_action,

                RecoveryOutcome.effective_action,

                RecoveryOutcome.recovered_amount_paise,

                RecoveryOutcome.reward,

                RecoveryOutcome.observation,

                RecoveryOutcome.reasons,

                RecoveryOutcome.outcome_verified,

                RecoveryOutcome.attribution_verified,

                RecoveryOutcome.simulation_only,

                RecoveryOutcome.execution_authorized,

                RecoveryOutcome.execution_performed,

                RecoveryOutcome.learning_allowed,

                RecoveryOutcome.feedback_expected,

                RecoveryOutcome.posterior_updated,

                RecoveryOutcome.learning_mode,

                RecoveryOutcome.deployment_status,
            )

            .where(
                *self.outcome_filters(request)
            )

            .order_by(RecoveryOutcome.id)
        )

        result = await self.session.execute(
            statement
        )

        return [

            dict(row)

            for row in result.mappings()
        ]

    async def get_feedback(
        self,
        request: AnalyticsRequest,
    ) -> list[dict]:

        statement = (

            select(

                RecoveryFeedback.id,

                RecoveryFeedback.outcome_id,

                RecoveryFeedback.feedback_status,

                RecoveryFeedback.reward,

                RecoveryFeedback.reward_assigned,

                RecoveryFeedback.reward_eligible,

                RecoveryFeedback.alpha_increment,

                RecoveryFeedback.beta_increment,

                RecoveryFeedback.recovered_amount_paise,

                RecoveryFeedback.outcome_verified,

                RecoveryFeedback.attribution_verified,

                RecoveryFeedback.simulation_only,

                RecoveryFeedback.execution_authorized,

                RecoveryFeedback.execution_performed,

                RecoveryFeedback.learning_allowed,

                RecoveryFeedback.feedback_expected,

                RecoveryFeedback.posterior_updated,

                RecoveryFeedback.learning_mode,

                RecoveryFeedback.deployment_status,

                RecoveryFeedback.reasons,
            )

            .select_from(RecoveryFeedback)

            .join(

                RecoveryOutcome,

                RecoveryOutcome.id
                == RecoveryFeedback.outcome_id,
            )

            .where(
                *self.outcome_filters(request)
            )

            .order_by(RecoveryFeedback.id)
        )

        result = await self.session.execute(
            statement
        )

        return [

            dict(row)

            for row in result.mappings()
        ]

    async def collect(
        self,
        request: AnalyticsRequest,
    ) -> dict:

        if self.session.in_transaction():

            raise RuntimeError(
                "Analytics requires a fresh database session."
            )

        async with self.session.begin():

            await self.session.execute(

                text(
                    "SET TRANSACTION ISOLATION LEVEL "
                    "REPEATABLE READ, READ ONLY"
                )
            )

            outcomes = await self.get_outcomes(
                request
            )

            feedback = await self.get_feedback(
                request
            )

        return {

            "outcomes": outcomes,

            "feedback": feedback,
        }