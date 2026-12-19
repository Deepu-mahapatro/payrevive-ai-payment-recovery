"""Enqueue recovery decisions for diagnosed payments."""

import argparse
import asyncio
import json

from sqlalchemy import select

from app.db.models import (
    Payment,
    Prediction,
)

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.messaging.queue_config import (
    DIAGNOSE_PAYMENT_TASK,
)

from app.db.models.task_execution import (
    TaskExecution,
)

from app.repositories.recovery_decision_repository import (
    validate_payment_id,
)

from app.services.outbox_service import (
    outbox_service,
)


async def enqueue(
    *,
    payment_id: str,
) -> None:

    validate_payment_id(payment_id)

    try:

        async with AsyncSessionLocal() as session:

            async with session.begin():

                payment = await session.scalar(
                    select(Payment).where(
                        Payment.razorpay_payment_id
                        == payment_id
                    )
                )

                if payment is None:

                    raise LookupError(
                        "Payment record not found."
                    )

                prediction = await session.scalar(
                    select(Prediction).where(
                        Prediction.payment_id
                        == payment.id
                    )
                )

                if prediction is None:

                    raise LookupError(
                        "Diagnosis record not found."
                    )

                execution = await session.scalar(
                    select(TaskExecution)
                    .where(
                        TaskExecution.payment_id
                        == payment_id,
                        TaskExecution.task_name
                        == DIAGNOSE_PAYMENT_TASK,
                        TaskExecution.status
                        == "succeeded",
                    )
                    .limit(1)
                )

                if execution is None:

                    raise RuntimeError(
                        "Successful diagnosis execution "
                        "not found."
                    )

                record = (
                    await outbox_service
                    .enqueue_recovery_decision(
                        session,
                        payment_id=payment_id,
                    )
                )

                result = {
                    "task_id": str(record.id),
                    "task_name": record.task_name,
                    "queue": record.queue_name,
                    "routing_key": record.routing_key,
                    "payment_id": payment_id,
                    "idempotency_key": (
                        record.idempotency_key
                    ),
                    "status": record.status,
                }

        print(
            json.dumps(
                result,
                indent=4,
            )
        )

        print(
            "Recovery outbox record committed."
        )

    finally:

        await close_database_connection()


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--payment-id",
        required=True,
    )

    args = parser.parse_args()

    asyncio.run(
        enqueue(
            payment_id=args.payment_id,
        )
    )


if __name__ == "__main__":

    main()