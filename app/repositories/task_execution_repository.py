"""Manage durable task execution state."""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.task_execution import TaskExecution
from app.tasks.retry_policy import (
    EXECUTION_LOCK_TIMEOUT_SECONDS,
    MAX_EXECUTION_ATTEMPTS,
)


class TaskExecutionRepository:

    async def get_by_id(
        self,
        session: AsyncSession,
        task_id: uuid.UUID,
    ) -> TaskExecution | None:

        statement = select(TaskExecution).where(
            TaskExecution.task_id == task_id
        )

        result = await session.execute(statement)

        return result.scalar_one_or_none()

    async def claim_execution(
        self,
        session: AsyncSession,
        *,
        task_id: uuid.UUID,
        task_name: str,
        payment_id: str,
    ) -> tuple[str, uuid.UUID | None, int]:

        now = datetime.now(timezone.utc)

        statement = (
            insert(TaskExecution)
            .values(
                task_id=task_id,
                task_name=task_name,
                payment_id=payment_id,
                status="pending",
                attempts=0,
            )
            .on_conflict_do_nothing(
                index_elements=["task_id"]
            )
        )

        await session.execute(statement)

        statement = (
            select(TaskExecution)
            .where(
                TaskExecution.task_id == task_id
            )
            .with_for_update()
        )

        result = await session.execute(statement)

        record = result.scalar_one()

        if (
            record.task_name != task_name
            or record.payment_id != payment_id
        ):
            raise ValueError(
                "Task execution identity conflict"
            )

        if record.status == "succeeded":

            return (
                "duplicate",
                None,
                record.attempts,
            )

        if record.status == "failed":

            return (
                "failed",
                None,
                record.attempts,
            )

        stale_before = now - timedelta(
            seconds=EXECUTION_LOCK_TIMEOUT_SECONDS
        )

        if (
            record.status == "running"
            and record.locked_at is not None
            and record.locked_at > stale_before
        ):

            return (
                "busy",
                None,
                record.attempts,
            )

        if record.attempts >= MAX_EXECUTION_ATTEMPTS:

            record.status = "failed"
            record.last_error = "ExecutionAttemptsExhausted"
            record.completed_at = now
            record.lock_token = None
            record.locked_at = None
            record.updated_at = now

            await session.flush()

            return (
                "failed",
                None,
                record.attempts,
            )

        record.status = "running"
        record.attempts += 1
        record.lock_token = uuid.uuid4()
        record.locked_at = now
        record.updated_at = now

        if record.started_at is None:
            record.started_at = now

        await session.flush()

        return (
            "claimed",
            record.lock_token,
            record.attempts,
        )

    async def mark_succeeded(
        self,
        session: AsyncSession,
        *,
        task_id: uuid.UUID,
        lock_token: uuid.UUID,
        result_status: str,
    ) -> bool:

        now = datetime.now(timezone.utc)

        statement = (
            update(TaskExecution)
            .where(
                TaskExecution.task_id == task_id,
                TaskExecution.status == "running",
                TaskExecution.lock_token == lock_token,
            )
            .values(
                status="succeeded",
                result_status=result_status,
                completed_at=now,
                lock_token=None,
                locked_at=None,
                last_error=None,
                updated_at=now,
            )
            .returning(TaskExecution.task_id)
        )

        result = await session.execute(statement)

        return result.scalar_one_or_none() is not None

    async def mark_retrying(
        self,
        session: AsyncSession,
        *,
        task_id: uuid.UUID,
        lock_token: uuid.UUID,
        error: str,
    ) -> bool:

        now = datetime.now(timezone.utc)

        statement = (
            update(TaskExecution)
            .where(
                TaskExecution.task_id == task_id,
                TaskExecution.status == "running",
                TaskExecution.lock_token == lock_token,
            )
            .values(
                status="retrying",
                last_error=error[:500],
                lock_token=None,
                locked_at=None,
                updated_at=now,
            )
            .returning(TaskExecution.task_id)
        )

        result = await session.execute(statement)

        return result.scalar_one_or_none() is not None

    async def mark_failed(
        self,
        session: AsyncSession,
        *,
        task_id: uuid.UUID,
        lock_token: uuid.UUID,
        error: str,
    ) -> bool:

        now = datetime.now(timezone.utc)

        statement = (
            update(TaskExecution)
            .where(
                TaskExecution.task_id == task_id,
                TaskExecution.status == "running",
                TaskExecution.lock_token == lock_token,
            )
            .values(
                status="failed",
                last_error=error[:500],
                completed_at=now,
                lock_token=None,
                locked_at=None,
                updated_at=now,
            )
            .returning(TaskExecution.task_id)
        )

        result = await session.execute(statement)

        return result.scalar_one_or_none() is not None


task_execution_repository = TaskExecutionRepository()