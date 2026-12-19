"""Retrieve stored recovery decisions and infrastructure status."""

import asyncio
import logging

from typing import Any

from app.cache.redis_client import (
    check_redis_connection,
)

from app.db.session import (
    AsyncSessionLocal,
    check_database_connection,
)

from app.messaging.queue_config import (
    RECOVERY_DECISION_QUEUE,
)

from app.repositories.recovery_decision_repository import (
    RecoveryDecisionRepository,
    SAFETY_FLAGS,
)

from app.schemas.recovery_query import (
    StoredRecoveryDecisionResponse,
    RecoveryDecisionListResponse,
    RecoveryExplanationResponse,
    RecoveryHealthResponse,
)

from app.services.recovery_decision_storage_service import (
    recovery_decision_storage_service,
)

from app.workers.celery_app import celery_app


logger = logging.getLogger(__name__)


class RecoveryQueryService:

    async def list_decisions(
        self,
        *,
        offset: int = 0,
        limit: int = 20,
        decision_status: str | None = None,
        selected_action: str | None = None,
    ) -> RecoveryDecisionListResponse:

        result = (
            await recovery_decision_storage_service
            .list_decisions(
                offset=offset,
                limit=limit,
                decision_status=decision_status,
                selected_action=selected_action,
            )
        )

        pagination = result["pagination"]

        result["pagination"] = {
            "total": pagination["total"],
            "limit": pagination["limit"],
            "offset": pagination["offset"],
            "count": pagination["returned"],
            "has_next": pagination["has_more"],
            "has_previous": (
                pagination["offset"] > 0
                and pagination["total"] > 0
            ),
        }

        return (
            RecoveryDecisionListResponse
            .model_validate(result)
        )

    async def get_decision(
        self,
        *,
        payment_id: str,
    ) -> StoredRecoveryDecisionResponse:

        result = (
            await recovery_decision_storage_service
            .get_decision(
                payment_id=payment_id,
            )
        )

        payload = {
            **result["decision"],
            "source": result["source"],
        }

        return (
            StoredRecoveryDecisionResponse
            .model_validate(payload)
        )

    async def get_explanation(
        self,
        *,
        payment_id: str,
    ) -> RecoveryExplanationResponse:

        decision = await self.get_decision(
            payment_id=payment_id,
        )

        return (
            RecoveryExplanationResponse
            .model_validate(
                decision.model_dump(
                    mode="python"
                )
            )
        )


def check_recovery_queue() -> dict[str, Any]:

    result = {
        "connected": False,
        "queue_available": False,
        "consumers": None,
        "messages": None,
    }

    try:

        with celery_app.connection_for_write() as connection:

            connection.ensure_connection(
                max_retries=0,
            )

            result["connected"] = True

            channel = connection.channel()

            try:

                queue = channel.queue_declare(
                    queue=RECOVERY_DECISION_QUEUE,
                    passive=True,
                )

                result.update(
                    {
                        "queue_available": True,
                        "consumers": int(
                            queue.consumer_count
                        ),
                        "messages": int(
                            queue.message_count
                        ),
                    }
                )

            finally:

                channel.close()

    except Exception as error:

        logger.warning(
            "Recovery queue health check failed: %s",
            type(error).__name__,
        )

    return result


async def safe_health_check(
    awaitable,
    default,
):

    try:

        return await asyncio.wait_for(
            awaitable,
            timeout=5,
        )

    except Exception as error:

        logger.warning(
            "Recovery health dependency unavailable: %s",
            type(error).__name__,
        )

        return default


async def count_stored_decisions() -> int:

    async with AsyncSessionLocal() as session:

        repository = RecoveryDecisionRepository(
            session
        )

        return await repository.count_decisions()


async def get_recovery_health() -> RecoveryHealthResponse:

    database, redis, broker = await asyncio.gather(

        safe_health_check(
            check_database_connection(),
            False,
        ),

        safe_health_check(
            check_redis_connection(),
            False,
        ),

        safe_health_check(
            asyncio.to_thread(
                check_recovery_queue
            ),
            {
                "connected": False,
                "queue_available": False,
                "consumers": None,
                "messages": None,
            },
        ),
    )

    stored_decisions = None

    if database is True:

        stored_decisions = await safe_health_check(
            count_stored_decisions(),
            None,
        )

    database_ready = (
        database is True
        and stored_decisions is not None
    )

    worker_ready = (
        broker["queue_available"]
        and broker["consumers"] is not None
        and broker["consumers"] > 0
    )

    if not database_ready:

        health_status = "unavailable"

    elif (
        redis is not True
        or not broker["connected"]
        or not worker_ready
    ):

        health_status = "degraded"

    else:

        health_status = "healthy"

    return RecoveryHealthResponse(

        status=health_status,

        database_status=(
            "connected"
            if database_ready
            else "unavailable"
        ),

        redis_status=(
            "connected"
            if redis is True
            else "unavailable"
        ),

        rabbitmq_status=(
            "connected"
            if broker["connected"]
            else "unavailable"
        ),

        recovery_queue=RECOVERY_DECISION_QUEUE,

        recovery_queue_available=(
            broker["queue_available"]
        ),

        recovery_worker_consumers=(
            broker["consumers"]
        ),

        queued_messages=broker["messages"],

        stored_decisions=stored_decisions,

        recovery_runtime_status="NOT_VERIFIED",

        recovery_execution_environment="Linux",

        api_recovery_artifacts_loaded=False,

        **SAFETY_FLAGS,
    )


recovery_query_service = RecoveryQueryService()