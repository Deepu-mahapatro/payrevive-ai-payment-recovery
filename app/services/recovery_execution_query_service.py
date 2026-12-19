"""Provide protected recovery execution queries."""

import asyncio
import json
import logging

from pydantic_core import to_jsonable_python

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache.redis_client import (
    check_redis_connection,
)

from app.core.config import get_api_settings

from app.core.exceptions import (
    ResourceNotFoundError,
)

from app.db.models.payment import Payment

from app.db.models.recovery_execution import (
    RecoveryExecution,
)

from app.db.session import (
    check_database_connection,
)

from app.messaging.queue_config import (
    RECOVERY_EXECUTION_QUEUE,
)

from app.schemas.execution_eligibility import (
    ExecutionEligibilityResult,
)

from app.schemas.recovery_execution_query import (
    RecoveryExecutionHealthResponse,
    RecoveryExecutionListResponse,
    RecoveryExecutionSimulationBody,
)

from app.schemas.recovery_execution_result import (
    RecoveryExecutionResult,
    RecoveryExecutionSimulationRequest,
)

from app.services.recovery_execution_service import (
    recovery_execution_service,
)


logger = logging.getLogger(__name__)


class RecoveryExecutionQueryService:

    @staticmethod
    def serialize_execution(
        execution: RecoveryExecution,
        payment_id: str,
    ) -> RecoveryExecutionResult:

        eligibility = execution.eligibility

        if not isinstance(eligibility, dict):
            raise RuntimeError(
                "Invalid stored execution eligibility."
            )

        if eligibility.get("payment_id") != payment_id:
            raise RuntimeError(
                "Stored execution payment identity mismatch."
            )

        if str(eligibility.get("decision_id")) != str(
            execution.decision_id
        ):
            raise RuntimeError(
                "Stored execution decision identity mismatch."
            )

        payload = {
            "execution_id": execution.id,
            "decision_id": execution.decision_id,
            "payment_id": payment_id,
            "order_id": eligibility.get("order_id"),
            "execution_source": execution.execution_source,
            "execution_status": execution.execution_status,
            "selected_action": execution.selected_action,
            "effective_action": execution.effective_action,
            "outstanding_amount_paise": (
                execution.outstanding_amount_paise
            ),
            "currency": execution.currency,
            "operation": execution.operation,
            "minimum_delay_minutes": (
                execution.minimum_delay_minutes
            ),
            "earliest_execution_at": (
                execution.earliest_execution_at
            ),
            "eligibility": eligibility,
            "payment_link": execution.payment_link,
            "plan_id": execution.plan_id,
            "block_reasons": execution.block_reasons,
            "message": execution.message,
            "execution_mode": execution.execution_mode,
            "simulation_only": execution.simulation_only,
            "recovery_blocked": execution.recovery_blocked,
            "execution_authorized": (
                execution.execution_authorized
            ),
            "execution_performed": (
                execution.execution_performed
            ),
            "gateway_called": execution.gateway_called,
            "customer_contacted": execution.customer_contacted,
            "payment_link_created": (
                execution.payment_link_created
            ),
            "automatic_payment_retry_allowed": (
                execution.automatic_payment_retry_allowed
            ),
            "manual_review_required": (
                execution.manual_review_required
            ),
            "learning_allowed": execution.learning_allowed,
            "feedback_expected": execution.feedback_expected,
            "deployment_status": execution.deployment_status,
            "latency_ms": execution.latency_ms,
            "created_at": execution.created_at,
        }

        result = RecoveryExecutionResult.model_validate_json(
            json.dumps(
                to_jsonable_python(payload),
                allow_nan=False,
            )
        )

        if result.execution_source != "DATABASE":
            raise RuntimeError(
                "Invalid permanent execution source."
            )

        if result.execution_status not in {
            "BLOCKED",
            "STOPPED",
        }:
            raise RuntimeError(
                "Invalid permanent execution status."
            )

        if result.payment_link is not None:
            raise RuntimeError(
                "Permanent execution contains a payment link."
            )

        if result.earliest_execution_at is not None:
            raise RuntimeError(
                "Permanent execution contains a schedule."
            )

        if result.minimum_delay_minutes != 0:
            raise RuntimeError(
                "Invalid permanent execution delay."
            )

        if result.effective_action not in {
            "STOP_RETRY",
            "MANUAL_REVIEW",
        }:
            raise RuntimeError(
                "Invalid permanent recovery action."
            )

        return result

    async def get_execution(
        self,
        session: AsyncSession,
        *,
        payment_id: str,
    ) -> RecoveryExecutionResult:

        statement = (
            select(
                RecoveryExecution,
                Payment.razorpay_payment_id,
            )
            .join(
                Payment,
                Payment.id == RecoveryExecution.payment_id,
            )
            .where(
                Payment.razorpay_payment_id == payment_id
            )
        )

        row = (
            await session.execute(statement)
        ).one_or_none()

        if row is None:
            raise ResourceNotFoundError(
                "Recovery execution was not found."
            )

        execution, external_payment_id = row

        return self.serialize_execution(
            execution,
            external_payment_id,
        )

    async def list_executions(
        self,
        session: AsyncSession,
        *,
        limit: int = 20,
        offset: int = 0,
        execution_status: str | None = None,
    ) -> RecoveryExecutionListResponse:

        if not 1 <= limit <= 100:
            raise ValueError(
                "Invalid pagination limit."
            )

        if offset < 0:
            raise ValueError(
                "Invalid pagination offset."
            )

        filters = []

        if execution_status is not None:

            if execution_status not in {
                "BLOCKED",
                "STOPPED",
            }:
                raise ValueError(
                    "Invalid execution status filter."
                )

            filters.append(
                RecoveryExecution.execution_status
                == execution_status
            )

        count_statement = (
            select(func.count(RecoveryExecution.id))
            .select_from(RecoveryExecution)
            .join(
                Payment,
                Payment.id == RecoveryExecution.payment_id,
            )
            .where(*filters)
        )

        total = int(
            (
                await session.execute(count_statement)
            ).scalar_one()
        )

        statement = (
            select(
                RecoveryExecution,
                Payment.razorpay_payment_id,
            )
            .join(
                Payment,
                Payment.id == RecoveryExecution.payment_id,
            )
            .where(*filters)
            .order_by(
                RecoveryExecution.created_at.desc(),
                RecoveryExecution.id.desc(),
            )
            .offset(offset)
            .limit(limit)
        )

        rows = (
            await session.execute(statement)
        ).all()

        items = [
            self.serialize_execution(
                execution,
                payment_id,
            )
            for execution, payment_id in rows
        ]

        return RecoveryExecutionListResponse(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
            has_more=offset + len(items) < total,
        )

    async def get_eligibility(
        self,
        session: AsyncSession,
        *,
        payment_id: str,
    ) -> ExecutionEligibilityResult:

        execution = await self.get_execution(
            session,
            payment_id=payment_id,
        )

        if execution.eligibility is None:
            raise RuntimeError(
                "Stored execution eligibility is unavailable."
            )

        return execution.eligibility

    @staticmethod
    def simulate(
        body: RecoveryExecutionSimulationBody,
    ) -> RecoveryExecutionResult:

        request = (
            RecoveryExecutionSimulationRequest.model_validate(
                body.model_dump()
            )
        )

        result = recovery_execution_service.simulate(
            request=request,
        )

        if result.execution_source != "CONTROLLED_SIMULATION":
            raise RuntimeError(
                "Unexpected simulation execution source."
            )

        return result

    @staticmethod
    def check_execution_queue() -> tuple[bool, bool, int]:

        from app.workers.celery_app import celery_app

        rabbitmq_available = False

        try:

            with celery_app.connection_for_read(
                connect_timeout=3,
            ) as connection:

                connection.connect()

                rabbitmq_available = True

                channel = connection.channel()

                try:

                    declaration = channel.queue_declare(
                        queue=RECOVERY_EXECUTION_QUEUE,
                        passive=True,
                    )

                    return (
                        True,
                        True,
                        int(declaration.consumer_count),
                    )

                finally:

                    if channel.is_open:
                        channel.close()

        except Exception as exc:

            logger.warning(
                "Execution queue health check failed: %s",
                type(exc).__name__,
            )

            return (
                rabbitmq_available,
                False,
                0,
            )

    async def health(
        self,
    ) -> RecoveryExecutionHealthResponse:

        settings = get_api_settings()

        try:

            database_available = bool(
                await asyncio.wait_for(
                    check_database_connection(),
                    timeout=5,
                )
            )

        except Exception:

            database_available = False

        redis_available = False

        if settings.redis_enabled:

            try:

                redis_available = bool(
                    await asyncio.wait_for(
                        check_redis_connection(),
                        timeout=5,
                    )
                )

            except Exception:

                redis_available = False

        try:

            (
                rabbitmq_available,
                queue_available,
                consumers,
            ) = await asyncio.wait_for(
                asyncio.to_thread(
                    self.check_execution_queue
                ),
                timeout=5,
            )

        except Exception:

            rabbitmq_available = False
            queue_available = False
            consumers = 0

        if not database_available:

            status = "unavailable"

        elif (
            not rabbitmq_available
            or not queue_available
            or consumers < 1
            or (
                settings.redis_enabled
                and not redis_available
            )
        ):

            status = "degraded"

        else:

            status = "healthy"

        return RecoveryExecutionHealthResponse(
            status=status,
            database_available=database_available,
            redis_available=redis_available,
            rabbitmq_available=rabbitmq_available,
            execution_queue_available=queue_available,
            execution_queue_consumers=consumers,
        )


recovery_execution_query_service = (
    RecoveryExecutionQueryService()
)