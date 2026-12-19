"""Manage transactional outbox records."""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.task_outbox import TaskOutbox


class TaskOutboxRepository:

    async def create(
        self,
        session: AsyncSession,
        *,
        task_name: str,
        queue_name: str,
        routing_key: str,
        payload: dict[str, Any],
        idempotency_key: str,
        max_attempts: int = 5,
    ) -> TaskOutbox:

        if max_attempts < 1:
            raise ValueError("max_attempts must be positive")

        statement = (
            insert(TaskOutbox)
            .values(
                id=uuid.uuid4(),
                task_name=task_name,
                queue_name=queue_name,
                routing_key=routing_key,
                payload=payload,
                idempotency_key=idempotency_key,
                status="pending",
                attempts=0,
                max_attempts=max_attempts,
            )
            .on_conflict_do_nothing(
                index_elements=["idempotency_key"]
            )
            .returning(TaskOutbox)
        )

        result = await session.execute(statement)

        record = result.scalar_one_or_none()

        if record is not None:
            return record

        record = await self.get_by_idempotency_key(
            session,
            idempotency_key,
        )

        if record is None:
            raise RuntimeError(
                "Unable to retrieve existing outbox record"
            )

        if (
            record.task_name != task_name
            or record.queue_name != queue_name
            or record.routing_key != routing_key
            or record.payload != payload
            or record.max_attempts != max_attempts
        ):
            raise ValueError(
                "Outbox idempotency key conflict"
            )

        return record

    async def get_by_id(
        self,
        session: AsyncSession,
        outbox_id: uuid.UUID,
    ) -> TaskOutbox | None:

        statement = select(TaskOutbox).where(
            TaskOutbox.id == outbox_id
        )

        result = await session.execute(statement)

        return result.scalar_one_or_none()

    async def get_by_idempotency_key(
        self,
        session: AsyncSession,
        idempotency_key: str,
    ) -> TaskOutbox | None:

        statement = select(TaskOutbox).where(
            TaskOutbox.idempotency_key == idempotency_key
        )

        result = await session.execute(statement)

        return result.scalar_one_or_none()

    async def claim_next(
        self,
        session: AsyncSession,
        *,
        lock_timeout_seconds: int = 120,
    ) -> TaskOutbox | None:

        if lock_timeout_seconds < 1:
            raise ValueError("Invalid lock timeout")

        now = datetime.now(timezone.utc)

        stale_before = now - timedelta(
            seconds=lock_timeout_seconds
        )

        statement = (
            select(TaskOutbox)
            .where(
                TaskOutbox.attempts
                < TaskOutbox.max_attempts,
                or_(
                    and_(
                        TaskOutbox.status == "pending",
                        TaskOutbox.available_at <= now,
                    ),
                    and_(
                        TaskOutbox.status == "publishing",
                        TaskOutbox.locked_at <= stale_before,
                    ),
                ),
            )
            .order_by(
                TaskOutbox.available_at,
                TaskOutbox.created_at,
                TaskOutbox.id,
            )
            .limit(1)
            .with_for_update(skip_locked=True)
        )

        result = await session.execute(statement)

        record = result.scalar_one_or_none()

        if record is None:
            return None

        record.status = "publishing"
        record.attempts += 1
        record.locked_at = now
        record.lock_token = uuid.uuid4()
        record.updated_at = now

        await session.flush()

        return record

    async def mark_published(
        self,
        session: AsyncSession,
        *,
        outbox_id: uuid.UUID,
        lock_token: uuid.UUID,
    ) -> bool:

        now = datetime.now(timezone.utc)

        statement = (
            update(TaskOutbox)
            .where(
                TaskOutbox.id == outbox_id,
                TaskOutbox.status == "publishing",
                TaskOutbox.lock_token == lock_token,
            )
            .values(
                status="published",
                published_at=now,
                locked_at=None,
                lock_token=None,
                last_error=None,
                updated_at=now,
            )
            .returning(TaskOutbox.id)
        )

        result = await session.execute(statement)

        return result.scalar_one_or_none() is not None

    async def mark_publication_failed(
        self,
        session: AsyncSession,
        *,
        outbox_id: uuid.UUID,
        lock_token: uuid.UUID,
        error: str,
    ) -> str | None:

        statement = (
            select(TaskOutbox)
            .where(
                TaskOutbox.id == outbox_id,
                TaskOutbox.status == "publishing",
                TaskOutbox.lock_token == lock_token,
            )
            .with_for_update()
        )

        result = await session.execute(statement)

        record = result.scalar_one_or_none()

        if record is None:
            return None

        now = datetime.now(timezone.utc)

        record.last_error = error[:500]
        record.locked_at = None
        record.lock_token = None
        record.updated_at = now

        if record.attempts >= record.max_attempts:

            record.status = "failed"

        else:

            retry_delay = min(
                30 * (2 ** min(record.attempts - 1, 5)),
                900,
            )

            record.status = "pending"

            record.available_at = now + timedelta(
                seconds=retry_delay
            )

        await session.flush()

        return record.status

    async def recover_exhausted_claims(
        self,
        session: AsyncSession,
        *,
        lock_timeout_seconds: int = 120,
    ) -> int:

        now = datetime.now(timezone.utc)

        stale_before = now - timedelta(
            seconds=lock_timeout_seconds
        )

        statement = (
            update(TaskOutbox)
            .where(
                TaskOutbox.status == "publishing",
                TaskOutbox.locked_at <= stale_before,
                TaskOutbox.attempts
                >= TaskOutbox.max_attempts,
            )
            .values(
                status="failed",
                locked_at=None,
                lock_token=None,
                last_error="PublicationLeaseExpired",
                updated_at=now,
            )
            .returning(TaskOutbox.id)
        )

        result = await session.execute(statement)

        return len(result.scalars().all())


task_outbox_repository = TaskOutboxRepository()