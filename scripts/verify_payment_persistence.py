"""Verifies Razorpay payment mapping and persistence."""

import argparse
import asyncio
import time

from datetime import timezone
from uuid import uuid4

from app.core.config import get_api_settings

from app.core.exceptions import (
    PaymentDataConflictError,
    RazorpayDataMappingError,
)

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.repositories import (
    OrderRepository,
    PaymentRepository,
)

from app.services.razorpay_mapper import (
    map_razorpay_payment,
)

from app.services.razorpay_service import (
    persist_razorpay_order,
    persist_razorpay_payment,
    synchronize_razorpay_payment,
)


def build_test_order() -> dict:
    """Creates a synthetic order for rollback-only tests."""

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


def build_test_payment(
    razorpay_order_id: str | None = None,
) -> dict:
    """Creates a synthetic failed payment."""

    return {
        "id": f"pay_TEST{uuid4().hex}",
        "order_id": razorpay_order_id,
        "amount": 50000,
        "currency": "INR",
        "status": "failed",
        "captured": False,
        "method": "netbanking",
        "bank": "CNRB",
        "international": False,
        "error_code": "BAD_REQUEST_ERROR",
        "error_description": "Payment declined by bank",
        "error_source": "bank",
        "error_step": "payment_authorization",
        "error_reason": "payment_failed",
        "created_at": int(time.time()),
    }


def expect_mapping_error(raw_payment: dict) -> None:

    try:

        map_razorpay_payment(raw_payment)

    except RazorpayDataMappingError:

        return

    raise AssertionError(
        "Invalid payment data was accepted."
    )


async def expect_conflict(operation) -> None:

    try:

        await operation()

    except PaymentDataConflictError:

        return

    raise AssertionError(
        "Conflicting payment data was accepted."
    )


def verify_payment_mapping() -> None:

    raw = build_test_payment()

    # Test 1
    mapped = map_razorpay_payment(raw)

    assert mapped["razorpay_payment_id"] == raw["id"]
    assert mapped["amount"] == 50000
    assert mapped["status"] == "failed"

    print("1. Valid payment mapping: PASSED")

    # Test 2
    assert mapped["error_code"] == "BAD_REQUEST_ERROR"
    assert mapped["error_source"] == "bank"
    assert mapped["error_step"] == "payment_authorization"
    assert mapped["error_reason"] == "payment_failed"

    print("2. Failure metadata mapping: PASSED")

    # Test 3
    card_payment = {
        **raw,
        "method": "card",
        "card": {
            "network": "MasterCard",
            "type": "credit",
            "issuer": "UTIB",
        },
    }

    mapped_card = map_razorpay_payment(card_payment)

    assert mapped_card["card_network"] == "MasterCard"
    assert mapped_card["card_type"] == "credit"
    assert mapped_card["card_issuer"] == "UTIB"

    print("3. Card metadata mapping: PASSED")

    # Test 4
    assert mapped["card_network"] is None
    assert mapped["card_type"] is None
    assert mapped["card_issuer"] is None

    print("4. Missing card metadata: PASSED")

    # Test 5
    assert mapped["razorpay_created_at"].tzinfo == (
        timezone.utc
    )

    assert int(
        mapped["razorpay_created_at"].timestamp()
    ) == raw["created_at"]

    print("5. UTC timestamp conversion: PASSED")

    # Test 6
    private_data = {
        **card_payment,
        "email": "synthetic@example.com",
        "contact": "0000000000",
        "token_id": "synthetic_token",
        "vpa": "synthetic@example",
        "card": {
            **card_payment["card"],
            "last4": "1234",
            "name": "Synthetic Customer",
        },
    }

    sanitized = map_razorpay_payment(private_data)

    assert len(sanitized) == 18

    assert not {
        "email",
        "contact",
        "token_id",
        "vpa",
        "last4",
        "name",
        "card",
    }.intersection(sanitized)

    print("6. Sensitive field exclusion: PASSED")

    # Test 7
    expect_mapping_error(
        {**raw, "id": "invalid"}
    )

    print("7. Invalid payment ID rejection: PASSED")

    # Test 8
    expect_mapping_error(
        {**raw, "order_id": "invalid"}
    )

    print("8. Invalid order ID rejection: PASSED")

    # Test 9
    expect_mapping_error(
        {**raw, "amount": -500}
    )

    print("9. Invalid amount rejection: PASSED")

    # Test 10
    expect_mapping_error(
        {**raw, "amount": "50000"}
    )

    print("10. Invalid amount type rejection: PASSED")

    # Test 11
    expect_mapping_error(
        {**raw, "currency": "USD"}
    )

    print("11. Unsupported currency rejection: PASSED")

    # Test 12
    expect_mapping_error(
        {**raw, "status": "invalid"}
    )

    print("12. Invalid status rejection: PASSED")

    # Test 13
    expect_mapping_error(
        {**raw, "captured": True}
    )

    print("13. Failed capture inconsistency: PASSED")

    # Test 14
    expect_mapping_error(
        {
            **raw,
            "status": "captured",
            "captured": False,
        }
    )

    print("14. Captured flag validation: PASSED")

    # Test 15
    expect_mapping_error(
        {**raw, "created_at": -1}
    )

    print("15. Invalid timestamp rejection: PASSED")

    # Test 16
    missing_amount = {
        key: value
        for key, value in raw.items()
        if key != "amount"
    }

    expect_mapping_error(missing_amount)

    print("16. Missing required field rejection: PASSED")


async def verify_payment_persistence() -> None:

    raw_order = build_test_order()

    raw_payment = build_test_payment(
        raw_order["id"]
    )

    independent = build_test_payment()

    other_order = build_test_order()

    async with AsyncSessionLocal() as session:

        orders = OrderRepository(session)

        payments = PaymentRepository(session)

        try:

            # Test 1
            failed = await persist_razorpay_payment(
                session,
                raw_payment,
                raw_order,
            )

            payment_uuid = failed.id

            assert failed.status == "failed"
            assert failed.id is not None

            print("1. Failed payment persistence: PASSED")

            # Test 2
            stored_order = await orders.get_by_razorpay_id(
                raw_order["id"]
            )

            assert stored_order is not None

            assert failed.order_id == stored_order.id

            print("2. Automatic order persistence: PASSED")

            # Test 3
            assert failed.error_code == "BAD_REQUEST_ERROR"
            assert failed.error_source == "bank"
            assert failed.error_reason == "payment_failed"

            print("3. Failure metadata storage: PASSED")

            # Test 4
            duplicate = await persist_razorpay_payment(
                session,
                raw_payment,
            )

            assert duplicate.id == payment_uuid

            print("4. Duplicate payment prevention: PASSED")

            # Test 5
            linked = await payments.get_by_order_id(
                stored_order.id
            )

            assert len(linked) == 1
            assert linked[0].id == payment_uuid

            print("5. Order-payment relationship: PASSED")

            # Test 6
            authorized_data = {
                **raw_payment,
                "status": "authorized",
                "captured": False,
                "error_code": None,
                "error_description": None,
                "error_source": None,
                "error_step": None,
                "error_reason": None,
            }

            authorized = await persist_razorpay_payment(
                session,
                authorized_data,
            )

            assert authorized.status == "authorized"
            assert authorized.id == payment_uuid

            print("6. Late authorization update: PASSED")

            # Test 7
            captured_data = {
                **authorized_data,
                "status": "captured",
                "captured": True,
            }

            captured = await persist_razorpay_payment(
                session,
                captured_data,
            )

            assert captured.status == "captured"
            assert captured.captured is True
            assert captured.id == payment_uuid

            print("7. Captured payment update: PASSED")

            # Test 8
            assert captured.error_code is None
            assert captured.error_reason is None

            print("8. Successful payment error clearing: PASSED")

            # Test 9
            stale = await persist_razorpay_payment(
                session,
                raw_payment,
            )

            assert stale.status == "captured"
            assert stale.captured is True

            print("9. Stale failed snapshot protection: PASSED")

            # Test 10
            stale = await persist_razorpay_payment(
                session,
                authorized_data,
            )

            assert stale.status == "captured"

            print("10. Stale authorized protection: PASSED")

            # Test 11
            refunded = await persist_razorpay_payment(
                session,
                {
                    **captured_data,
                    "status": "refunded",
                },
            )

            assert refunded.status == "refunded"

            print("11. Refunded payment update: PASSED")

            # Test 12
            stale = await persist_razorpay_payment(
                session,
                captured_data,
            )

            assert stale.status == "refunded"

            print("12. Refunded state protection: PASSED")

            # Test 13
            await expect_conflict(
                lambda: persist_razorpay_payment(
                    session,
                    {
                        **raw_payment,
                        "amount": 25000,
                    },
                )
            )

            print("13. Immutable amount protection: PASSED")

            # Test 14
            await expect_conflict(
                lambda: persist_razorpay_payment(
                    session,
                    {
                        **raw_payment,
                        "created_at": (
                            raw_payment["created_at"] + 60
                        ),
                    },
                )
            )

            print("14. Immutable timestamp protection: PASSED")

            # Test 15
            await persist_razorpay_order(
                session,
                other_order,
            )

            await expect_conflict(
                lambda: persist_razorpay_payment(
                    session,
                    {
                        **raw_payment,
                        "order_id": other_order["id"],
                    },
                )
            )

            print("15. Immutable order link protection: PASSED")

            # Test 16
            await expect_conflict(
                lambda: persist_razorpay_payment(
                    session,
                    {
                        **raw_payment,
                        "id": f"pay_TEST{uuid4().hex}",
                        "amount": 75000,
                    },
                )
            )

            print("16. Excess payment amount rejection: PASSED")

            # Test 17
            await expect_conflict(
                lambda: persist_razorpay_payment(
                    session,
                    raw_payment,
                    other_order,
                )
            )

            print("17. Mismatched order rejection: PASSED")

            # Test 18
            await expect_conflict(
                lambda: persist_razorpay_payment(
                    session,
                    build_test_payment(
                        f"order_TEST{uuid4().hex}"
                    ),
                )
            )

            print("18. Missing associated order rejection: PASSED")

            # Test 19
            unlinked = await persist_razorpay_payment(
                session,
                independent,
            )

            assert unlinked.order_id is None

            print("19. Order-independent payment: PASSED")

            # Test 20
            linked = await persist_razorpay_payment(
                session,
                {
                    **independent,
                    "order_id": raw_order["id"],
                },
            )

            assert linked.order_id == stored_order.id
            assert linked.id == unlinked.id

            print("20. Existing payment order linking: PASSED")

            # Test 21
            stored = await payments.get_by_razorpay_id(
                raw_payment["id"]
            )

            assert stored.id == payment_uuid
            assert stored.status == "refunded"
            assert stored.amount == 50000

            print("21. Final payment consistency: PASSED")

        finally:

            await session.rollback()

    # Test 22
    async with AsyncSessionLocal() as session:

        orders = OrderRepository(session)

        payments = PaymentRepository(session)

        assert await orders.get_by_razorpay_id(
            raw_order["id"]
        ) is None

        assert await orders.get_by_razorpay_id(
            other_order["id"]
        ) is None

        assert await payments.get_by_razorpay_id(
            raw_payment["id"]
        ) is None

        assert await payments.get_by_razorpay_id(
            independent["id"]
        ) is None

        print("22. Combined transaction rollback: PASSED")


async def verify_actual_payment(
    razorpay_payment_id: str,
) -> None:
    """Synchronizes an existing Razorpay test-mode payment."""

    async with AsyncSessionLocal() as session:

        try:

            payment = await synchronize_razorpay_payment(
                session,
                razorpay_payment_id,
            )

            payment_uuid = payment.id

            print("1. Actual Razorpay payment fetch: PASSED")

            await session.commit()

            print("2. Actual payment database commit: PASSED")

        except Exception:

            await session.rollback()
            raise

    async with AsyncSessionLocal() as session:

        payments = PaymentRepository(session)

        orders = OrderRepository(session)

        stored = await payments.get_by_razorpay_id(
            razorpay_payment_id
        )

        assert stored is not None
        assert stored.id == payment_uuid

        print("3. Committed payment retrieval: PASSED")

        if stored.order_id is not None:

            order = await orders.get_by_id(
                stored.order_id
            )

            assert order is not None

            assert order.currency == stored.currency

            assert stored.amount <= order.amount

        print("4. Payment relationship consistency: PASSED")

        print("\nSTORED PAYMENT")
        print("-" * 60)

        print(f"Internal UUID: {stored.id}")
        print(f"Payment ID: {stored.razorpay_payment_id}")
        print(f"Order UUID: {stored.order_id}")
        print(f"Amount: {stored.amount}")
        print(f"Currency: {stored.currency}")
        print(f"Status: {stored.status}")
        print(f"Captured: {stored.captured}")
        print(f"Method: {stored.method}")
        print(f"Bank: {stored.bank}")
        print(f"Error code: {stored.error_code}")
        print(f"Error source: {stored.error_source}")
        print(f"Error step: {stored.error_step}")
        print(f"Error reason: {stored.error_reason}")

    async with AsyncSessionLocal() as session:

        try:

            synchronized = await synchronize_razorpay_payment(
                session,
                razorpay_payment_id,
            )

            assert synchronized.id == payment_uuid

            await session.commit()

            print("\n5. Actual payment resynchronization: PASSED")

        except Exception:

            await session.rollback()
            raise


async def main(payment_ids: list[str]) -> None:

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
        print("RAZORPAY PAYMENT PERSISTENCE VERIFICATION")
        print("=" * 60)

        print("\nPAYMENT MAPPING TESTS")
        print("-" * 60)

        verify_payment_mapping()

        print("\nPAYMENT PERSISTENCE TESTS")
        print("-" * 60)

        await verify_payment_persistence()

        for payment_id in payment_ids:

            print(f"\nACTUAL PAYMENT: {payment_id}")
            print("-" * 60)

            await verify_actual_payment(payment_id)

        actual_tests = len(payment_ids) * 5

        total_tests = 16 + 22 + actual_tests

        print("\n" + "=" * 60)
        print("VERIFICATION SUMMARY")
        print("=" * 60)

        print("Payment mapping tests: 16/16 PASSED")
        print("Payment persistence tests: 22/22 PASSED")

        if actual_tests:

            print(
                f"Actual payment tests: "
                f"{actual_tests}/{actual_tests} PASSED"
            )

        else:

            print("Actual payment tests: NOT RUN")

        print(
            f"Total tests: "
            f"{total_tests}/{total_tests} PASSED"
        )

        print("Synthetic test records retained: 0")

        print(
            f"Actual payments synchronized: "
            f"{len(payment_ids)}"
        )

        print("All executed verification tests passed.")

    finally:

        await close_database_connection()

        print("Database connections released.")


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--payment-id",
        action="append",
        default=[],
        help="Existing Razorpay test-mode payment ID.",
    )

    args = parser.parse_args()

    asyncio.run(
        main(args.payment_id)
    )