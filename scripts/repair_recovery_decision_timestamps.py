"""Repair invalid recovery decision timestamps."""

import argparse
import asyncio

from sqlalchemy import select, update

from app.db.models import (
    Payment,
    RecoveryDecision,
)

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.cache.redis_client import (
    close_redis_connection,
)

from app.services.recovery_decision_storage_service import (
    recovery_decision_storage_service,
)


async def repair_timestamps(
    *,
    apply: bool,
) -> None:

    payment_ids = []

    try:

        async with AsyncSessionLocal() as session:

            async with session.begin():

                statement = (
                    select(
                        RecoveryDecision,
                        Payment.razorpay_payment_id,
                    )
                    .join(
                        Payment,
                        Payment.id
                        == RecoveryDecision.payment_id,
                    )
                    .where(
                        RecoveryDecision.updated_at
                        < RecoveryDecision.created_at
                    )
                    .with_for_update(
                        of=RecoveryDecision
                    )
                )

                result = await session.execute(
                    statement
                )

                rows = result.all()

                print(
                    "Invalid timestamps found:",
                    len(rows),
                )

                for decision, payment_id in rows:

                    print(
                        "Decision:",
                        decision.id,
                    )

                    print(
                        "Created:",
                        decision.created_at,
                    )

                    print(
                        "Updated:",
                        decision.updated_at,
                    )

                    if apply:

                        await session.execute(
                            update(RecoveryDecision)
                            .where(
                                RecoveryDecision.id
                                == decision.id
                            )
                            .values(
                                updated_at=(
                                    decision.created_at
                                )
                            )
                        )

                        payment_ids.append(
                            payment_id
                        )

        if not apply:

            print(
                "Preview completed. No records modified."
            )

            return

        for payment_id in payment_ids:

            await (
                recovery_decision_storage_service
                .invalidate_cache(
                    payment_id=payment_id,
                )
            )

            await (
                recovery_decision_storage_service
                .get_decision(
                    payment_id=payment_id,
                )
            )

        print(
            "Records repaired:",
            len(payment_ids),
        )

        async with AsyncSessionLocal() as session:

            remaining = await session.execute(
                select(RecoveryDecision.id)
                .where(
                    RecoveryDecision.updated_at
                    < RecoveryDecision.created_at
                )
            )

            invalid = remaining.scalars().all()

            print(
                "Remaining invalid timestamps:",
                len(invalid),
            )

            if invalid:

                raise RuntimeError(
                    "Timestamp verification failed."
                )

        print(
            "Timestamp repair completed successfully."
        )

    finally:

        try:

            await close_redis_connection()

        finally:

            await close_database_connection()


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--apply",
        action="store_true",
    )

    args = parser.parse_args()

    asyncio.run(
        repair_timestamps(
            apply=args.apply,
        )
    )


if __name__ == "__main__":

    main()