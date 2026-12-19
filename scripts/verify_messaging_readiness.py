"""Verify essential messaging infrastructure readiness."""

import asyncio

from sqlalchemy import text

from app.db.models.task_outbox import TaskOutbox
from app.db.models.task_execution import TaskExecution
from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)
from app.messaging.queue_config import (
    PAYMENT_PROCESSING_QUEUE,
    PROCESS_PAYMENT_FAILURE_TASK,
    DEAD_LETTER_QUEUE,
    DEAD_LETTER_EXCHANGE_NAME,
    DEAD_LETTER_ROUTING_KEY,
    PAYMENT_DIAGNOSIS_QUEUE,
    PAYMENT_DIAGNOSIS_ROUTING_KEY,
    DIAGNOSE_PAYMENT_TASK,
    TASK_ROUTES
)
from app.tasks.retry_policy import (
    MAX_EXECUTION_ATTEMPTS,
    MAX_DELIVERY_RETRIES,
    calculate_retry_delay,
)
from app.workers.celery_app import celery_app


async def verify_database() -> None:

    expected_tables = {
        "task_outbox": 16,
        "task_executions": 13,
    }

    assert len(TaskOutbox.__table__.columns) == 16

    assert len(TaskExecution.__table__.columns) == 13

    async with AsyncSessionLocal() as session:

        result = await session.execute(
            text("SELECT 1")
        )

        assert result.scalar_one() == 1

        print("PostgreSQL connection: PASSED")

        for table_name, expected_count in (
            expected_tables.items()
        ):

            result = await session.execute(
                text("""
                    SELECT COUNT(*)
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                    AND table_name = :table_name
                """),
                {
                    "table_name": table_name,
                },
            )

            assert (
                result.scalar_one() == expected_count
            )

            result = await session.execute(
                text("""
                    SELECT c.relrowsecurity
                    FROM pg_class AS c
                    JOIN pg_namespace AS n
                    ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public'
                    AND c.relname = :table_name
                """),
                {
                    "table_name": table_name,
                },
            )

            assert result.scalar_one() is True

            print(
                f"{table_name} schema and RLS: PASSED"
            )


def verify_broker() -> None:

    with celery_app.connection_for_write() as connection:

        connection.ensure_connection(
            max_retries=1
        )

        print("RabbitMQ connection: PASSED")

        channel = connection.channel()

        try:

            channel.queue_declare(
                queue=PAYMENT_PROCESSING_QUEUE,
                passive=True,
            )

            print(
                "Payment processing queue: PASSED"
            )

            channel.queue_declare(
                queue=DEAD_LETTER_QUEUE,
                passive=True,
            )

            print(
                "Dead-letter queue: PASSED"
            )

        finally:

            channel.close()


def verify_worker_configuration() -> None:

    celery_app.loader.import_default_modules()

    assert (
        PROCESS_PAYMENT_FAILURE_TASK
        in celery_app.tasks
    )

    print("Celery task registration: PASSED")

    task = celery_app.tasks[
        PROCESS_PAYMENT_FAILURE_TASK
    ]

    assert task.acks_late is True

    assert task.reject_on_worker_lost is True

    assert task.ignore_result is True

    assert task.max_retries == MAX_DELIVERY_RETRIES

    assert (
        celery_app.conf.worker_prefetch_multiplier
        == 1
    )

    assert (
        celery_app.conf.task_default_queue
        == PAYMENT_PROCESSING_QUEUE
    )

    assert (
        celery_app.conf.broker_transport_options
        .get("confirm_publish")
        is True
    )

    assert (
        "app.workers.worker_lifecycle"
        in celery_app.conf.imports
    )

    print("Worker configuration: PASSED")

    queues = {
        queue.name: queue
        for queue in celery_app.conf.task_queues
    }

    assert PAYMENT_PROCESSING_QUEUE in queues

    assert DEAD_LETTER_QUEUE not in queues

    processing_queue = queues[
        PAYMENT_PROCESSING_QUEUE
    ]

    arguments = processing_queue.queue_arguments

    assert (
        arguments["x-dead-letter-exchange"]
        == DEAD_LETTER_EXCHANGE_NAME
    )

    assert (
        arguments["x-dead-letter-routing-key"]
        == DEAD_LETTER_ROUTING_KEY
    )

    print("Dead-letter configuration: PASSED")

    assert MAX_EXECUTION_ATTEMPTS == 5

    assert MAX_DELIVERY_RETRIES == 20

    assert [
        calculate_retry_delay(attempt)
        for attempt in range(1, 5)
    ] == [30, 60, 120, 240]

    print("Retry policy: PASSED")

    print("Worker lifecycle registration: PASSED")

def verify_diagnosis_configuration() -> None:

    assert DIAGNOSE_PAYMENT_TASK in celery_app.tasks

    print("Diagnosis task registration: PASSED")

    task = celery_app.tasks[DIAGNOSE_PAYMENT_TASK]

    assert task.acks_late is True
    assert task.reject_on_worker_lost is True
    assert task.ignore_result is True
    assert task.max_retries == MAX_DELIVERY_RETRIES

    print("Diagnosis task configuration: PASSED")

    queues = {
        queue.name: queue
        for queue in celery_app.conf.task_queues
    }

    assert PAYMENT_DIAGNOSIS_QUEUE in queues

    print("Diagnosis queue configuration: PASSED")

    route = TASK_ROUTES[DIAGNOSE_PAYMENT_TASK]

    assert route["queue"] == PAYMENT_DIAGNOSIS_QUEUE

    assert (
        route["routing_key"]
        == PAYMENT_DIAGNOSIS_ROUTING_KEY
    )

    print("Diagnosis routing: PASSED")

    arguments = queues[
        PAYMENT_DIAGNOSIS_QUEUE
    ].queue_arguments

    assert (
        arguments["x-dead-letter-exchange"]
        == DEAD_LETTER_EXCHANGE_NAME
    )

    assert (
        arguments["x-dead-letter-routing-key"]
        == DEAD_LETTER_ROUTING_KEY
    )

    print("Diagnosis dead-letter configuration: PASSED")

    with celery_app.connection_for_write() as connection:

        connection.ensure_connection(
            max_retries=1
        )

        channel = connection.channel()

        try:

            channel.queue_declare(
                queue=PAYMENT_DIAGNOSIS_QUEUE,
                passive=True,
            )

        finally:

            channel.close()

    print("RabbitMQ diagnosis queue: PASSED")
    
async def main() -> None:

    print("\nPHASE 6 MESSAGING READINESS\n")

    try:

        await verify_database()

        await asyncio.to_thread(
            verify_broker
        )

        verify_worker_configuration()
        await asyncio.to_thread(
            verify_diagnosis_configuration
        )
        print(
            "\nPayment and diagnosis messaging readiness: PASSED"
        )

    finally:

        await close_database_connection()


if __name__ == "__main__":

    asyncio.run(main())