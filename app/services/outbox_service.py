"""Coordinate durable task creation and publication."""

import asyncio
import logging
from typing import Any
from uuid import UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.task_outbox import TaskOutbox
from app.db.session import AsyncSessionLocal
from app.repositories.recovery_decision_repository import (
    validate_payment_id,
)
from app.messaging.publisher import rabbitmq_publisher
from app.messaging.queue_config import (
    PAYMENT_PROCESSING_QUEUE,
    PAYMENT_PROCESSING_ROUTING_KEY,
    PROCESS_PAYMENT_FAILURE_TASK,
    PAYMENT_DIAGNOSIS_QUEUE,
    PAYMENT_DIAGNOSIS_ROUTING_KEY,
    DIAGNOSE_PAYMENT_TASK,
    RECOVERY_DECISION_QUEUE,
    RECOVERY_DECISION_ROUTING_KEY,
    DECIDE_RECOVERY_TASK,
    RECOVERY_EXECUTION_QUEUE,
    RECOVERY_EXECUTION_ROUTING_KEY,
    EXECUTE_RECOVERY_TASK,
    RECOVERY_FEEDBACK_QUEUE,
    RECOVERY_FEEDBACK_ROUTING_KEY,
    PROCESS_RECOVERY_FEEDBACK_TASK,
)
from app.repositories.task_outbox_repository import (
    task_outbox_repository,
)


logger = logging.getLogger(__name__)


class OutboxService:

    LOCK_TIMEOUT_SECONDS = 120

    async def enqueue_payment_failure(
        self,
        session: AsyncSession,
        *,
        payment_id: str,
        event_id: str,
    ) -> TaskOutbox:

        if not payment_id or not event_id:
            raise ValueError(
                "Payment ID and event ID are required"
            )

        payload = {
            "payment_id": payment_id,
        }

        idempotency_key = (
            f"payment_failure:{payment_id}"
        )

        return await task_outbox_repository.create(
            session,
            task_name=PROCESS_PAYMENT_FAILURE_TASK,
            queue_name=PAYMENT_PROCESSING_QUEUE,
            routing_key=PAYMENT_PROCESSING_ROUTING_KEY,
            payload=payload,
            idempotency_key=idempotency_key,
            max_attempts=5,
        )
    async def enqueue_payment_diagnosis(
        self,
        session: AsyncSession,
        *,
        payment_id: str,
    ) -> TaskOutbox:

        if (
            not isinstance(payment_id, str)
            or not payment_id.startswith("pay_")
            or not 5 <= len(payment_id) <= 100
        ):
            raise ValueError(
                "Invalid payment identifier"
            )

        return await task_outbox_repository.create(
            session,
            task_name=DIAGNOSE_PAYMENT_TASK,
            queue_name=PAYMENT_DIAGNOSIS_QUEUE,
            routing_key=PAYMENT_DIAGNOSIS_ROUTING_KEY,
            payload={
                "payment_id": payment_id,
            },
            idempotency_key=(
                f"payment_diagnosis:{payment_id}"
            ),
            max_attempts=5,
        )
    async def enqueue_recovery_decision(
        self,
        session: AsyncSession,
        *,
        payment_id: str,
    ) -> TaskOutbox:

        validate_payment_id(payment_id)

        if not session.in_transaction():

            raise RuntimeError(
                "Active database transaction required."
            )

        return await task_outbox_repository.create(
            session,
            task_name=DECIDE_RECOVERY_TASK,
            queue_name=RECOVERY_DECISION_QUEUE,
            routing_key=RECOVERY_DECISION_ROUTING_KEY,
            payload={
                "payment_id": payment_id,
            },
            idempotency_key=(
                f"recovery_decision:{payment_id}"
            ),
            max_attempts=5,
        )
    
    async def enqueue_recovery_execution(
        self,
        session: AsyncSession,
        *,
        payment_id: str,
        decision_id: UUID,
    ) -> TaskOutbox:

        validate_payment_id(payment_id)

        if not isinstance(decision_id, UUID):
            raise ValueError(
                "Invalid recovery decision identifier."
            )

        if not session.in_transaction():
            raise RuntimeError(
                "Active database transaction required."
            )

        return await task_outbox_repository.create(
            session,
            task_name=EXECUTE_RECOVERY_TASK,
            queue_name=RECOVERY_EXECUTION_QUEUE,
            routing_key=RECOVERY_EXECUTION_ROUTING_KEY,
            payload={
                "payment_id": payment_id,
                "decision_id": str(decision_id),
            },
            idempotency_key=(
                f"recovery_execution:{payment_id}"
            ),
            max_attempts=5,
        )
    async def enqueue_recovery_feedback(
        self,
        session: AsyncSession,
        *,
        payment_id: str,
        decision_id: UUID,
        execution_id: UUID,
    ) -> TaskOutbox:

        validate_payment_id(payment_id)

        if not isinstance(decision_id, UUID):
            raise ValueError(
                "Invalid recovery decision identifier."
            )

        if not isinstance(execution_id, UUID):
            raise ValueError(
                "Invalid recovery execution identifier."
            )

        if not session.in_transaction():
            raise RuntimeError(
                "Active database transaction required."
            )

        return await task_outbox_repository.create(
            session,
            task_name=PROCESS_RECOVERY_FEEDBACK_TASK,
            queue_name=RECOVERY_FEEDBACK_QUEUE,
            routing_key=RECOVERY_FEEDBACK_ROUTING_KEY,
            payload={
                "payment_id": payment_id,
                "decision_id": str(decision_id),
                "execution_id": str(execution_id),
            },
            idempotency_key=(
                f"recovery_feedback:{payment_id}"
            ),
            max_attempts=5,
        )
        
    async def publish_next(self) -> str:

        async with AsyncSessionLocal() as session:

            async with session.begin():

                await (
                    task_outbox_repository
                    .recover_exhausted_claims(
                        session,
                        lock_timeout_seconds=(
                            self.LOCK_TIMEOUT_SECONDS
                        ),
                    )
                )

                record = await (
                    task_outbox_repository.claim_next(
                        session,
                        lock_timeout_seconds=(
                            self.LOCK_TIMEOUT_SECONDS
                        ),
                    )
                )

                if record is None:
                    return "empty"

                outbox_id = record.id
                lock_token = record.lock_token
                task_name = record.task_name
                queue_name = record.queue_name
                routing_key = record.routing_key
                payload = dict(record.payload)

        if lock_token is None:
            raise RuntimeError(
                "Claimed record has no lock token"
            )

        try:

            await asyncio.to_thread(
                rabbitmq_publisher.publish_task,
                task_id=outbox_id,
                task_name=task_name,
                queue_name=queue_name,
                routing_key=routing_key,
                payload=payload,
            )

        except Exception as exc:

            error_name = type(exc).__name__

            async with AsyncSessionLocal() as session:

                async with session.begin():

                    status = await (
                        task_outbox_repository
                        .mark_publication_failed(
                            session,
                            outbox_id=outbox_id,
                            lock_token=lock_token,
                            error=error_name,
                        )
                    )

            logger.warning(
                "Outbox publication failed: "
                "outbox_id=%s error=%s status=%s",
                outbox_id,
                error_name,
                status,
            )

            return status or "claim_lost"

        async with AsyncSessionLocal() as session:

            async with session.begin():

                updated = await (
                    task_outbox_repository.mark_published(
                        session,
                        outbox_id=outbox_id,
                        lock_token=lock_token,
                    )
                )

        if not updated:

            logger.warning(
                "Outbox publication confirmed but "
                "claim was lost: outbox_id=%s",
                outbox_id,
            )

            return "claim_lost"

        logger.info(
            "Outbox task published: outbox_id=%s",
            outbox_id,
        )

        return "published"

    async def publish_pending(
        self,
        *,
        limit: int = 20,
    ) -> dict[str, Any]:

        if not 1 <= limit <= 100:
            raise ValueError(
                "Limit must be between 1 and 100"
            )

        summary = {
            "processed": 0,
            "published": 0,
            "pending": 0,
            "failed": 0,
            "claim_lost": 0,
        }

        for _ in range(limit):

            status = await self.publish_next()

            if status == "empty":
                break

            summary["processed"] += 1
            summary[status] += 1

        return summary


outbox_service = OutboxService()