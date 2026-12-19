"""Configures asynchronous Alembic database migrations."""

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy.engine import Connection

from app.db.base import Base
from app.db.session import engine

from app.db.models import Order, Payment, WebhookEvent
from app.db.models.payment_downtime import PaymentDowntime
from app.db.models.task_outbox import TaskOutbox
from app.db.models.task_execution import TaskExecution
from app.db.models.prediction import Prediction
from app.db.models.recovery_decision import RecoveryDecision
from app.db.models.recovery_execution import RecoveryExecution
from app.db.models.recovery_outcome import RecoveryOutcome
from app.db.models.recovery_feedback import RecoveryFeedback
config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)


target_metadata = Base.metadata


def include_name(name, type_, parent_names):

    if type_ == "schema":
        return name is None

    if type_ == "table":
        return name in target_metadata.tables

    return True


def run_migrations_offline() -> None:

    context.configure(
        dialect_name="postgresql",
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
        version_table="alembic_version",
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(
    connection: Connection,
) -> None:

    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_schemas=False,
        include_name=include_name,
        compare_type=True,
        compare_server_default=True,
        version_table="alembic_version",
        transaction_per_migration=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:

    try:

        async with engine.connect() as connection:

            await connection.run_sync(
                do_run_migrations
            )

    finally:

        await engine.dispose()


def run_migrations_online() -> None:

    asyncio.run(
        run_async_migrations()
    )


if context.is_offline_mode():

    run_migrations_offline()

else:

    run_migrations_online()