"""Enqueue protected execution for an existing decision."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import asyncio

from sqlalchemy import select

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.db.models.payment import Payment
from app.db.models.recovery_decision import RecoveryDecision

from app.messaging.queue_config import (
    DECIDE_RECOVERY_TASK,
)

from app.repositories.task_outbox_repository import (
    task_outbox_repository,
)

from app.repositories.task_execution_repository import (
    task_execution_repository,
)

from app.repositories.recovery_decision_repository import (
    validate_payment_id,
)

from app.services.outbox_service import outbox_service


DEFAULT_PAYMENT_ID = verification_payment_id()


async def enqueue(payment_id: str):

    validate_payment_id(payment_id)

    async with AsyncSessionLocal() as session:

        async with session.begin():

            decision = await session.scalar(
                select(RecoveryDecision)
                .join(
                    Payment,
                    Payment.id == RecoveryDecision.payment_id,
                )
                .where(
                    Payment.razorpay_payment_id
                    == payment_id
                )
            )

            if decision is None:

                raise RuntimeError(
                    "Recovery decision not found."
                )

            decision_outbox = await (
                task_outbox_repository
                .get_by_idempotency_key(
                    session,
                    f"recovery_decision:{payment_id}",
                )
            )

            if decision_outbox is None:

                raise RuntimeError(
                    "Recovery decision outbox not found."
                )

            if (
                decision_outbox.task_name
                != DECIDE_RECOVERY_TASK
                or decision_outbox.payload
                != {"payment_id": payment_id}
                or decision_outbox.status != "published"
            ):

                raise RuntimeError(
                    "Recovery decision outbox is invalid."
                )

            decision_task = await (
                task_execution_repository.get_by_id(
                    session,
                    decision_outbox.id,
                )
            )

            if (
                decision_task is None
                or decision_task.status != "succeeded"
                or decision_task.task_name
                != DECIDE_RECOVERY_TASK
                or decision_task.payment_id != payment_id
                or decision_task.result_status
                != decision.decision_status
            ):

                raise RuntimeError(
                    "Recovery decision task is not completed."
                )

            if decision.decision_source != "DATABASE":

                raise ValueError(
                    "Invalid recovery decision source."
                )

            if decision.selected_action not in {
                "STOP_RETRY",
                "MANUAL_REVIEW",
            }:

                raise ValueError(
                    "Recovery decision is not approved."
                )

            if (
                decision.simulation_only is not True
                or decision.recovery_blocked is not True
                or decision.execution_authorized is not False
                or decision.automatic_payment_retry_allowed
                is not False
                or decision.manual_review_required is not True
                or decision.learning_allowed is not False
                or decision.feedback_expected is not False
                or decision.deployment_status
                != "NOT_APPROVED"
            ):

                raise ValueError(
                    "Unsafe recovery decision."
                )

            existing = await (
                task_outbox_repository
                .get_by_idempotency_key(
                    session,
                    f"recovery_execution:{payment_id}",
                )
            )

            record = await (
                outbox_service.enqueue_recovery_execution(
                    session,
                    payment_id=payment_id,
                    decision_id=decision.id,
                )
            )

            result = {
                "payment_id": payment_id,
                "decision_id": str(decision.id),
                "outbox_id": str(record.id),
                "task_name": record.task_name,
                "queue": record.queue_name,
                "routing_key": record.routing_key,
                "idempotency_key": record.idempotency_key,
                "status": record.status,
                "created": existing is None,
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

        print("RECOVERY EXECUTION OUTBOX")

        for key, value in result.items():

            print(f"{key}: {value}")

    finally:

        await close_database_connection()

    return 0


if __name__ == "__main__":

    raise SystemExit(asyncio.run(main()))