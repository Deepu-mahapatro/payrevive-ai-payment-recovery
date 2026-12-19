"""Verifies database transaction management and integration."""

import asyncio
import time

from uuid import uuid4

from sqlalchemy import delete, func, select, text

from app.core.config import get_api_settings

from app.core.exceptions import DatabasePersistenceError

from app.db.models import Order, Payment

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.repositories import (
    OrderRepository,
    PaymentRepository,
)

from app.services.razorpay_service import (
    database_transaction,
    persist_razorpay_order,
    persist_razorpay_payment,
)


class IntentionalRollback(Exception):
    """Triggers rollback during transaction testing."""


def build_order() -> dict:
    """Creates an isolated synthetic order."""

    return {
        "id": f"order_TEST{uuid4().hex}",
        "amount": 50000,
        "amount_paid": 0,
        "amount_due": 50000,
        "currency": "INR",
        "receipt": f"test_{uuid4().hex}",
        "status": "attempted",
        "attempts": 1,
        "created_at": int(time.time()),
    }


def build_payment(order_id: str) -> dict:
    """Creates an isolated synthetic failed payment."""

    return {
        "id": f"pay_TEST{uuid4().hex}",
        "order_id": order_id,
        "amount": 50000,
        "currency": "INR",
        "status": "failed",
        "captured": False,
        "method": "netbanking",
        "bank": "CNRB",
        "error_code": "BAD_REQUEST_ERROR",
        "error_source": "bank",
        "error_step": "payment_authorization",
        "error_reason": "payment_failed",
        "created_at": int(time.time()),
    }


async def verify_integration() -> None:

    committed_order = build_order()

    committed_payment = build_payment(
        committed_order["id"]
    )

    rollback_order = build_order()

    rollback_payment = build_payment(
        rollback_order["id"]
    )

    constraint_order = build_order()

    order_ids = [
        committed_order["id"],
        rollback_order["id"],
        constraint_order["id"],
    ]

    payment_ids = [
        committed_payment["id"],
        rollback_payment["id"],
    ]

    try:

        # Test 1: Database connectivity.
        async with AsyncSessionLocal() as session:

            result = await session.execute(
                text("SELECT 1")
            )

            assert result.scalar_one() == 1

        print("1. Database connectivity: PASSED")

        # Test 2: Commit order and payment together.
        async with AsyncSessionLocal() as session:

            async with database_transaction(session):

                payment = await persist_razorpay_payment(
                    session,
                    committed_payment,
                    committed_order,
                )

                payment_uuid = payment.id

        print("2. Combined transaction commit: PASSED")

        # Test 3: Retrieve committed order.
        async with AsyncSessionLocal() as session:

            orders = OrderRepository(session)

            order = await orders.get_by_razorpay_id(
                committed_order["id"]
            )

            assert order is not None

            order_uuid = order.id

        print("3. Committed order retrieval: PASSED")

        # Test 4: Retrieve committed payment.
        async with AsyncSessionLocal() as session:

            payments = PaymentRepository(session)

            payment = await payments.get_by_razorpay_id(
                committed_payment["id"]
            )

            assert payment is not None
            assert payment.id == payment_uuid

        print("4. Committed payment retrieval: PASSED")

        # Test 5: Verify foreign key relationship.
        assert payment.order_id == order_uuid

        print("5. Order-payment relationship: PASSED")

        # Test 6: Verify failure metadata.
        assert payment.status == "failed"
        assert payment.captured is False
        assert payment.error_source == "bank"
        assert payment.error_reason == "payment_failed"

        print("6. Failure metadata integrity: PASSED")

        # Test 7: Resynchronize existing records.
        async with AsyncSessionLocal() as session:

            async with database_transaction(session):

                payment = await persist_razorpay_payment(
                    session,
                    committed_payment,
                    committed_order,
                )

                assert payment.id == payment_uuid

        print("7. Idempotent record synchronization: PASSED")

        # Test 8: Verify duplicate prevention.
        async with AsyncSessionLocal() as session:

            order_count = await session.scalar(
                select(func.count())
                .select_from(Order)
                .where(
                    Order.razorpay_order_id
                    == committed_order["id"]
                )
            )

            payment_count = await session.scalar(
                select(func.count())
                .select_from(Payment)
                .where(
                    Payment.razorpay_payment_id
                    == committed_payment["id"]
                )
            )

            assert order_count == 1
            assert payment_count == 1

        print("8. Duplicate prevention: PASSED")

        # Test 9: Trigger intentional rollback.
        async with AsyncSessionLocal() as session:

            try:

                async with database_transaction(session):

                    await persist_razorpay_payment(
                        session,
                        rollback_payment,
                        rollback_order,
                    )

                    raise IntentionalRollback()

            except IntentionalRollback:

                pass

            else:

                raise AssertionError(
                    "Expected rollback exception was not raised."
                )

        print("9. Intentional transaction rollback: PASSED")

        # Test 10: Verify rolled-back order is absent.
        async with AsyncSessionLocal() as session:

            orders = OrderRepository(session)

            order = await orders.get_by_razorpay_id(
                rollback_order["id"]
            )

            assert order is None

        print("10. Rolled-back order absence: PASSED")

        # Test 11: Verify rolled-back payment is absent.
        async with AsyncSessionLocal() as session:

            payments = PaymentRepository(session)

            payment = await payments.get_by_razorpay_id(
                rollback_payment["id"]
            )

            assert payment is None

        print("11. Rolled-back payment absence: PASSED")

        # Test 12: Trigger a database constraint failure.
        async with AsyncSessionLocal() as session:

            try:

                async with database_transaction(session):

                    order = await persist_razorpay_order(
                        session,
                        constraint_order,
                    )

                    # Deliberately violate amount > 0.
                    order.amount = -1

                    await session.flush()

            except DatabasePersistenceError:

                pass

            else:

                raise AssertionError(
                    "Expected database constraint failure."
                )

        print("12. Database error translation: PASSED")

        # Test 13: Verify failed transaction was rolled back.
        async with AsyncSessionLocal() as session:

            orders = OrderRepository(session)

            order = await orders.get_by_razorpay_id(
                constraint_order["id"]
            )

            assert order is None

        print("13. Constraint failure rollback: PASSED")

        # Test 14: Verify connection remains usable.
        async with AsyncSessionLocal() as session:

            result = await session.execute(
                text("SELECT 10 + 20")
            )

            assert result.scalar_one() == 30

        print("14. Post-failure database connectivity: PASSED")

    finally:

        # Remove only records generated by this execution.
        async with AsyncSessionLocal() as session:

            async with session.begin():

                await session.execute(
                    delete(Payment).where(
                        Payment.razorpay_payment_id.in_(
                            payment_ids
                        )
                    )
                )

                await session.execute(
                    delete(Order).where(
                        Order.razorpay_order_id.in_(
                            order_ids
                        )
                    )
                )

    # Test 15: Verify synthetic record cleanup.
    async with AsyncSessionLocal() as session:

        remaining_orders = await session.scalar(
            select(func.count())
            .select_from(Order)
            .where(
                Order.razorpay_order_id.in_(order_ids)
            )
        )

        remaining_payments = await session.scalar(
            select(func.count())
            .select_from(Payment)
            .where(
                Payment.razorpay_payment_id.in_(
                    payment_ids
                )
            )
        )

        assert remaining_orders == 0
        assert remaining_payments == 0

    print("15. Synthetic record cleanup: PASSED")


async def main() -> None:

    settings = get_api_settings()

    try:

        if settings.app_environment not in {
            "development",
            "testing",
        }:

            raise RuntimeError(
                "Verification is restricted to "
                "development and testing environments."
            )

        print("=" * 60)
        print("DATABASE INTEGRATION VERIFICATION")
        print("=" * 60)

        await verify_integration()

        print("\n" + "=" * 60)
        print("VERIFICATION SUMMARY")
        print("=" * 60)

        print("Total integration tests: 15/15 PASSED")
        print("Transaction commit: VERIFIED")
        print("Transaction rollback: VERIFIED")
        print("Database error handling: VERIFIED")
        print("Duplicate prevention: VERIFIED")
        print("Synthetic test records retained: 0")
        print("All integration tests passed.")

    finally:

        await close_database_connection()

        print("Database connections released.")


if __name__ == "__main__":

    asyncio.run(main())