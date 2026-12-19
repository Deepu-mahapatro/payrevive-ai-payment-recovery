"""Provide protected recovery outcome and feedback queries."""

import asyncio
import json
import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache.redis_client import check_redis_connection

from app.cache.recovery_feedback_cache import (
    validate_feedback_payload,
)

from app.core.config import get_api_settings

from app.core.exceptions import (
    ResourceConflictError,
    ResourceNotFoundError,
)

from app.db.models.payment import Payment

from app.db.models.recovery_outcome import RecoveryOutcome

from app.db.models.recovery_feedback import RecoveryFeedback

from app.db.session import check_database_connection

from app.messaging.queue_config import RECOVERY_FEEDBACK_QUEUE

from app.repositories.recovery_execution_repository import (
    validate_payment_id,
)

from app.repositories.recovery_outcome_repository import (
    RecoveryOutcomeRepository,
)

from app.repositories.recovery_feedback_repository import (
    RecoveryFeedbackRepository,
)

from app.schemas.recovery_outcome_tracking import (
    RecoveryOutcomeTrackingResult,
)

from app.schemas.recovery_feedback_query import (
    RecoveryFeedbackData,
    RecoveryFeedbackResponse,
    RecoveryFeedbackListResponse,
    RecoveryFeedbackHealthResponse,
)

from app.services.recovery_feedback_storage_service import (
    recovery_feedback_storage_service,
)


logger = logging.getLogger(__name__)


class RecoveryFeedbackQueryService:

    @staticmethod
    def serialize_feedback(
        *,
        payment_id: str,
        payload: dict,
    ) -> RecoveryFeedbackData:

        validate_payment_id(payment_id)

        validate_feedback_payload(
            payment_id=payment_id,
            payload=payload,
        )

        return RecoveryFeedbackData.model_validate_json(
            json.dumps(
                payload,
                allow_nan=False,
            )
        )

    async def get_outcome(
        self,
        session: AsyncSession,
        *,
        payment_id: str,
    ) -> RecoveryOutcomeTrackingResult:

        validate_payment_id(payment_id)

        repository = RecoveryOutcomeRepository(session)

        tracking = await repository.get_tracking(
            payment_id=payment_id,
        )

        if tracking is None:

            raise ResourceNotFoundError(
                "Recovery outcome was not found."
            )

        return tracking

    async def get_feedback(
        self,
        *,
        payment_id: str,
    ) -> RecoveryFeedbackResponse:

        validate_payment_id(payment_id)

        result = (
            await recovery_feedback_storage_service.get_feedback(
                payment_id=payment_id,
            )
        )

        data = self.serialize_feedback(
            payment_id=payment_id,
            payload=result["data"],
        )

        return RecoveryFeedbackResponse(
            source=result["source"],
            data=data,
        )

    async def list_feedback(
        self,
        session: AsyncSession,
        *,
        limit: int = 20,
        offset: int = 0,
        outcome_status: str | None = None,
    ) -> RecoveryFeedbackListResponse:

        if type(limit) is not int or not 1 <= limit <= 100:

            raise ValueError("Invalid pagination limit.")

        if type(offset) is not int or not 0 <= offset <= 100000:

            raise ValueError("Invalid pagination offset.")

        if outcome_status not in {
            None,
            "BLOCKED",
            "STOPPED",
        }:

            raise ValueError("Invalid outcome status.")

        statement = (
            select(Payment.razorpay_payment_id)
            .select_from(RecoveryFeedback)
            .join(
                RecoveryOutcome,
                RecoveryOutcome.id
                == RecoveryFeedback.outcome_id,
            )
            .join(
                Payment,
                Payment.id == RecoveryOutcome.payment_id,
            )
        )

        if outcome_status is not None:

            statement = statement.where(
                RecoveryOutcome.outcome_status
                == outcome_status
            )

        count_statement = (
            select(func.count())
            .select_from(statement.subquery())
        )

        total = int(
            await session.scalar(count_statement) or 0
        )

        statement = (
            statement
            .order_by(
                RecoveryFeedback.calculated_at.desc(),
                RecoveryFeedback.id.desc(),
            )
            .offset(offset)
            .limit(limit)
        )

        payment_ids = (
            await session.scalars(statement)
        ).all()

        items = []

        outcome_repository = RecoveryOutcomeRepository(
            session
        )

        feedback_repository = RecoveryFeedbackRepository(
            session
        )

        for payment_id in payment_ids:

            tracking = await outcome_repository.get_tracking(
                payment_id=payment_id,
            )

            if tracking is None:

                raise ResourceConflictError(
                    "Stored feedback outcome is unavailable."
                )

            reward = await feedback_repository.get_reward(
                outcome=tracking.outcome,
            )

            if reward is None:

                raise ResourceConflictError(
                    "Stored outcome feedback is unavailable."
                )

            payload = (
                recovery_feedback_storage_service.build_payload(
                    tracking=tracking,
                    reward=reward,
                )
            )

            items.append(
                self.serialize_feedback(
                    payment_id=payment_id,
                    payload=payload,
                )
            )

        return RecoveryFeedbackListResponse(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
            has_more=offset + len(items) < total,
        )

    @staticmethod
    def check_feedback_queue() -> tuple[bool, bool, int]:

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
                        queue=RECOVERY_FEEDBACK_QUEUE,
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
                "Feedback queue health check failed: %s",
                type(exc).__name__,
            )

            return (
                rabbitmq_available,
                False,
                0,
            )

    async def health(
        self,
    ) -> RecoveryFeedbackHealthResponse:

        settings = get_api_settings()

        database_available = False

        redis_available = False

        rabbitmq_available = False

        queue_available = False

        consumers = 0

        try:

            database_available = bool(
                await asyncio.wait_for(
                    check_database_connection(),
                    timeout=5,
                )
            )

        except Exception:

            database_available = False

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
                    self.check_feedback_queue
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

        return RecoveryFeedbackHealthResponse(
            status=status,
            database_available=database_available,
            redis_available=redis_available,
            rabbitmq_available=rabbitmq_available,
            feedback_queue_available=queue_available,
            feedback_queue_consumers=consumers,
        )


recovery_feedback_query_service = (
    RecoveryFeedbackQueryService()
)