"""Enqueue protected feedback for an existing execution."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import asyncio

from uuid import UUID

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.messaging.queue_config import (
    EXECUTE_RECOVERY_TASK,
    RECOVERY_EXECUTION_QUEUE,
    RECOVERY_EXECUTION_ROUTING_KEY,
)

from app.repositories.recovery_execution_repository import (
    RecoveryExecutionRepository,
    validate_payment_id,
)

from app.repositories.task_outbox_repository import (
    task_outbox_repository,
)

from app.repositories.task_execution_repository import (
    task_execution_repository,
)

from app.services.outbox_service import outbox_service

from app.tasks.recovery_execution_tasks import (
    validate_worker_execution,
)


DEFAULT_PAYMENT_ID = verification_payment_id()


async def enqueue(payment_id: str) -> dict:

    validate_payment_id(payment_id)

    async with AsyncSessionLocal() as session:

        async with session.begin():

            repository = RecoveryExecutionRepository(
                session
            )

            execution = await repository.get_payload(
                payment_id=payment_id
            )

            if execution is None:

                raise RuntimeError(
                    "Recovery execution not found."
                )

            decision_id = UUID(
                execution["decision_id"]
            )

            execution_id = UUID(
                execution["execution_id"]
            )

            validate_worker_execution(
                execution,
                payment_id=payment_id,
                decision_id=decision_id,
            )

            execution_outbox = await (
                task_outbox_repository
                .get_by_idempotency_key(
                    session,
                    f"recovery_execution:{payment_id}",
                )
            )

            if (
                execution_outbox is None
                or execution_outbox.task_name
                != EXECUTE_RECOVERY_TASK
                or execution_outbox.queue_name
                != RECOVERY_EXECUTION_QUEUE
                or execution_outbox.routing_key
                != RECOVERY_EXECUTION_ROUTING_KEY
                or execution_outbox.status
                != "published"
                or execution_outbox.payload != {
                    "payment_id": payment_id,
                    "decision_id": str(decision_id),
                }
            ):

                raise RuntimeError(
                    "Recovery execution outbox is invalid."
                )

            execution_task = await (
                task_execution_repository.get_by_id(
                    session,
                    execution_outbox.id,
                )
            )

            if (
                execution_task is None
                or execution_task.status != "succeeded"
                or execution_task.task_name
                != EXECUTE_RECOVERY_TASK
                or execution_task.payment_id
                != payment_id
                or execution_task.result_status
                != execution["execution_status"]
            ):

                raise RuntimeError(
                    "Recovery execution task is incomplete."
                )

            record = await (
                outbox_service.enqueue_recovery_feedback(
                    session,
                    payment_id=payment_id,
                    decision_id=decision_id,
                    execution_id=execution_id,
                )
            )

            result = {
                "payment_id": payment_id,
                "decision_id": str(decision_id),
                "execution_id": str(execution_id),
                "outbox_id": str(record.id),
                "task_name": record.task_name,
                "queue": record.queue_name,
                "routing_key": record.routing_key,
                "idempotency_key": record.idempotency_key,
                "status": record.status,
                "learning_allowed": False,
                "deployment_status": "NOT_APPROVED",
            }

    return result


async def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--payment-id",
        default=DEFAULT_PAYMENT_ID,
    )

    args = parser.parse_args()

    try:

        result = await enqueue(
            args.payment_id
        )

        print("RECOVERY FEEDBACK OUTBOX")

        for key, value in result.items():
            print(f"{key}: {value}")

    finally:

        await close_database_connection()

    return 0


if __name__ == "__main__":

    raise SystemExit(
        asyncio.run(main())
    )