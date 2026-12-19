"""Inspect abandoned and failed background tasks."""

import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, func

from app.db.models.task_execution import TaskExecution
from app.db.models.task_outbox import TaskOutbox
from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)
from app.tasks.retry_policy import (
    EXECUTION_LOCK_TIMEOUT_SECONDS,
)


async def inspect_task_recovery() -> None:

    now = datetime.now(timezone.utc)

    execution_cutoff = now - timedelta(
        seconds=EXECUTION_LOCK_TIMEOUT_SECONDS
    )

    async with AsyncSessionLocal() as session:

        statement = (
            select(
                TaskOutbox.status,
                func.count(),
            )
            .group_by(TaskOutbox.status)
            .order_by(TaskOutbox.status)
        )

        result = await session.execute(statement)

        outbox_counts = dict(result.all())

        statement = (
            select(
                TaskExecution.status,
                func.count(),
            )
            .group_by(TaskExecution.status)
            .order_by(TaskExecution.status)
        )

        result = await session.execute(statement)

        execution_counts = dict(result.all())

        statement = (
            select(TaskExecution)
            .where(
                TaskExecution.status == "running",
                TaskExecution.locked_at <= execution_cutoff,
            )
            .order_by(TaskExecution.locked_at)
            .limit(100)
        )

        result = await session.execute(statement)

        stale_executions = result.scalars().all()

        statement = (
            select(TaskExecution)
            .where(
                TaskExecution.status == "retrying",
                TaskExecution.updated_at <= execution_cutoff,
            )
            .order_by(TaskExecution.updated_at)
            .limit(100)
        )

        result = await session.execute(statement)

        old_retries = result.scalars().all()

        statement = (
            select(TaskOutbox)
            .outerjoin(
                TaskExecution,
                TaskOutbox.id == TaskExecution.task_id,
            )
            .where(
                TaskOutbox.status == "published",
                TaskOutbox.published_at <= execution_cutoff,
                TaskExecution.task_id.is_(None),
            )
            .order_by(TaskOutbox.published_at)
            .limit(100)
        )

        result = await session.execute(statement)

        untracked_tasks = result.scalars().all()

        print("\nTASK OUTBOX STATUS")

        for status in (
            "pending",
            "publishing",
            "published",
            "failed",
        ):

            print(
                f"{status}: "
                f"{outbox_counts.get(status, 0)}"
            )

        print("\nTASK EXECUTION STATUS")

        for status in (
            "pending",
            "running",
            "retrying",
            "succeeded",
            "failed",
        ):

            print(
                f"{status}: "
                f"{execution_counts.get(status, 0)}"
            )

        print("\nRECOVERY INSPECTION")

        print(
            "Stale executions found:",
            len(stale_executions),
        )

        for record in stale_executions:

            print(
                "Stale execution:",
                record.task_id,
                "attempts:",
                record.attempts,
            )

        print(
            "Older retry records found:",
            len(old_retries),
        )

        for record in old_retries:

            print(
                "Retrying task:",
                record.task_id,
                "attempts:",
                record.attempts,
            )

        print(
            "Published tasks without execution records:",
            len(untracked_tasks),
        )

        for record in untracked_tasks:

            print(
                "Untracked published task:",
                record.id,
            )

        print(
            "\nRecovery inspection completed"
        )

        print(
            "No database records were modified"
        )


async def main() -> None:

    try:

        await inspect_task_recovery()

    finally:

        await close_database_connection()


if __name__ == "__main__":

    asyncio.run(main())