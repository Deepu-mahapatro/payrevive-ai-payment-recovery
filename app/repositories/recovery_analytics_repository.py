"""Read recovery analytics from PostgreSQL."""

from sqlalchemy import select, text

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.recovery_decision import RecoveryDecision

from app.db.models.recovery_execution import RecoveryExecution

from app.schemas.analytics import AnalyticsRequest


class RecoveryAnalyticsRepository:

    def __init__(self, session: AsyncSession):

        self.session = session

    async def get_decisions(
        self,
        request: AnalyticsRequest,
    ) -> list[dict]:

        statement = (

            select(

                RecoveryDecision.id,

                RecoveryDecision.decision_source,

                RecoveryDecision.decision_status,

                RecoveryDecision.eligibility_status,

                RecoveryDecision.selected_action,

                RecoveryDecision.selection_method,

                RecoveryDecision.latency_ms,

                RecoveryDecision.simulation_only,

                RecoveryDecision.execution_authorized,

                RecoveryDecision.automatic_payment_retry_allowed,

                RecoveryDecision.learning_allowed,

                RecoveryDecision.feedback_expected,

                RecoveryDecision.manual_review_required,

                RecoveryDecision.deployment_status,
            )

            .where(

                RecoveryDecision.currency
                == request.currency,

                RecoveryDecision.created_at
                >= request.date_range.start,

                RecoveryDecision.created_at
                < request.date_range.end,
            )

            .order_by(RecoveryDecision.id)
        )

        result = await self.session.execute(
            statement
        )

        return [
            dict(row)
            for row in result.mappings()
        ]

    async def get_executions(
        self,
        request: AnalyticsRequest,
    ) -> list[dict]:

        statement = (

            select(

                RecoveryExecution.id,

                RecoveryExecution.decision_id,

                RecoveryExecution.execution_source,

                RecoveryExecution.execution_status,

                RecoveryExecution.selected_action,

                RecoveryExecution.effective_action,

                RecoveryExecution.operation,

                RecoveryExecution.block_reasons,

                RecoveryExecution.latency_ms,

                RecoveryExecution.execution_mode,

                RecoveryExecution.simulation_only,

                RecoveryExecution.execution_authorized,

                RecoveryExecution.execution_performed,

                RecoveryExecution.gateway_called,

                RecoveryExecution.customer_contacted,

                RecoveryExecution.payment_link_created,

                RecoveryExecution.automatic_payment_retry_allowed,

                RecoveryExecution.learning_allowed,

                RecoveryExecution.feedback_expected,

                RecoveryExecution.manual_review_required,

                RecoveryExecution.deployment_status,
            )

            .where(

                RecoveryExecution.currency
                == request.currency,

                RecoveryExecution.created_at
                >= request.date_range.start,

                RecoveryExecution.created_at
                < request.date_range.end,
            )

            .order_by(RecoveryExecution.id)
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

            decisions = await self.get_decisions(
                request
            )

            executions = await self.get_executions(
                request
            )

        return {

            "decisions": decisions,

            "executions": executions,
        }