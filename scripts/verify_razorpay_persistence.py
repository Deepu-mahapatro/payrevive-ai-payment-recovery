"""Verifies Razorpay order mapping and database persistence."""

import argparse
import asyncio
import time

from datetime import timezone
from uuid import uuid4

from app.core.config import get_api_settings

from app.core.exceptions import (
    RazorpayDataMappingError,
    OrderDataConflictError,
)

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.repositories import OrderRepository

from app.services.razorpay_mapper import (
    map_razorpay_order,
)

from app.services.razorpay_service import (
    persist_razorpay_order,
    synchronize_razorpay_order,
)

from razorpay_integration.client import client


def build_test_order() -> dict:
    """Creates a synthetic Razorpay order response."""

    test_id = uuid4().hex

    return {
        "id": f"order_TEST{test_id}",
        "entity": "order",
        "amount": 50000,
        "amount_paid": 0,
        "amount_due": 50000,
        "currency": "INR",
        "receipt": f"test_{test_id}",
        "status": "created",
        "attempts": 0,
        "created_at": int(time.time()),
    }


def expect_mapping_error(raw_order: dict) -> None:

    try:
        map_razorpay_order(raw_order)

    except RazorpayDataMappingError:
        return

    raise AssertionError(
        "Invalid order data was accepted."
    )


def verify_order_mapping() -> None:

    raw_order = build_test_order()

    # Test 1: Valid order mapping
    mapped = map_razorpay_order(raw_order)

    assert mapped["razorpay_order_id"] == raw_order["id"]
    assert mapped["amount"] == 50000
    assert mapped["currency"] == "INR"

    print("1. Valid order mapping: PASSED")

    # Test 2: UTC timestamp conversion
    assert mapped["razorpay_created_at"].tzinfo == (
        timezone.utc
    )

    assert int(
        mapped["razorpay_created_at"].timestamp()
    ) == raw_order["created_at"]

    print("2. UTC timestamp conversion: PASSED")

    # Test 3: Exclude unexpected fields
    mapped = map_razorpay_order(
        {
            **raw_order,
            "unexpected_field": "test",
            "notes": {"internal": "test"},
        }
    )

    assert "unexpected_field" not in mapped
    assert "notes" not in mapped
    assert len(mapped) == 9

    print("3. Field allowlist: PASSED")

    # Test 4: Missing optional receipt
    without_receipt = {
        key: value
        for key, value in raw_order.items()
        if key != "receipt"
    }

    assert map_razorpay_order(
        without_receipt
    )["receipt"] is None

    print("4. Optional receipt handling: PASSED")

    # Test 5: Missing required field
    invalid = {
        key: value
        for key, value in raw_order.items()
        if key != "amount"
    }

    expect_mapping_error(invalid)

    print("5. Missing required field rejection: PASSED")

    # Test 6: Invalid amount
    expect_mapping_error(
        {**raw_order, "amount": -500}
    )

    print("6. Invalid amount rejection: PASSED")

    # Test 7: Incorrect data type
    expect_mapping_error(
        {**raw_order, "amount": "50000"}
    )

    print("7. Invalid data type rejection: PASSED")

    # Test 8: Invalid order identifier
    expect_mapping_error(
        {**raw_order, "id": "invalid123"}
    )

    print("8. Invalid order ID rejection: PASSED")

    # Test 9: Unsupported currency
    expect_mapping_error(
        {**raw_order, "currency": "USD"}
    )

    print("9. Unsupported currency rejection: PASSED")

    # Test 10: Invalid order status
    expect_mapping_error(
        {**raw_order, "status": "invalid"}
    )

    print("10. Invalid order status rejection: PASSED")

    # Test 11: Inconsistent amounts
    expect_mapping_error(
        {**raw_order, "amount_due": 10000}
    )

    print("11. Inconsistent amount rejection: PASSED")

    # Test 12: Invalid paid order
    expect_mapping_error(
        {**raw_order, "status": "paid"}
    )

    print("12. Invalid paid order rejection: PASSED")

    # Test 13: Invalid timestamp
    expect_mapping_error(
        {**raw_order, "created_at": -1}
    )

    print("13. Invalid timestamp rejection: PASSED")

    # Test 14: Invalid attempts
    expect_mapping_error(
        {**raw_order, "attempts": -1}
    )

    print("14. Invalid attempts rejection: PASSED")


async def verify_order_persistence() -> None:

    raw_order = build_test_order()

    razorpay_order_id = raw_order["id"]

    async with AsyncSessionLocal() as session:

        repository = OrderRepository(session)

        try:

            # Test 1: Persist a new order
            order = await persist_razorpay_order(
                session,
                raw_order,
            )

            internal_id = order.id

            assert internal_id is not None
            assert order.status == "created"

            print("1. Order persistence: PASSED")

            # Test 2: Duplicate order persistence
            duplicate = await persist_razorpay_order(
                session,
                raw_order,
            )

            assert duplicate.id == internal_id

            print("2. Duplicate order prevention: PASSED")

            # Test 3: Update order to attempted
            attempted = await persist_razorpay_order(
                session,
                {
                    **raw_order,
                    "status": "attempted",
                    "attempts": 1,
                },
            )

            assert attempted.id == internal_id
            assert attempted.status == "attempted"
            assert attempted.attempts == 1

            print("3. Attempted order update: PASSED")

            # Test 4: Update order to paid
            paid = await persist_razorpay_order(
                session,
                {
                    **raw_order,
                    "status": "paid",
                    "amount_paid": 50000,
                    "amount_due": 0,
                    "attempts": 2,
                },
            )

            assert paid.id == internal_id
            assert paid.status == "paid"
            assert paid.amount_paid == 50000

            print("4. Paid order update: PASSED")

            # Test 5: Reject stale created snapshot
            stale = await persist_razorpay_order(
                session,
                raw_order,
            )

            assert stale.status == "paid"
            assert stale.amount_paid == 50000
            assert stale.attempts == 2

            print("5. Stale created snapshot protection: PASSED")

            # Test 6: Reject stale attempted snapshot
            stale = await persist_razorpay_order(
                session,
                {
                    **raw_order,
                    "status": "attempted",
                    "attempts": 1,
                },
            )

            assert stale.status == "paid"
            assert stale.amount_due == 0

            print("6. Stale attempted snapshot protection: PASSED")

            # Test 7: Reject conflicting immutable amount
            try:

                await persist_razorpay_order(
                    session,
                    {
                        **raw_order,
                        "amount": 75000,
                        "amount_paid": 75000,
                        "amount_due": 0,
                        "status": "paid",
                        "attempts": 2,
                    },
                )

            except OrderDataConflictError:

                print("7. Immutable amount protection: PASSED")

            else:

                raise AssertionError(
                    "Conflicting amount was accepted."
                )

            # Test 8: Reject conflicting creation timestamp
            try:

                await persist_razorpay_order(
                    session,
                    {
                        **raw_order,
                        "created_at": (
                            raw_order["created_at"] + 60
                        ),
                    },
                )

            except OrderDataConflictError:

                print("8. Immutable timestamp protection: PASSED")

            else:

                raise AssertionError(
                    "Conflicting timestamp was accepted."
                )

            # Test 9: Reject conflicting receipt
            try:

                await persist_razorpay_order(
                    session,
                    {
                        **raw_order,
                        "receipt": "different_receipt",
                    },
                )

            except OrderDataConflictError:

                print("9. Immutable receipt protection: PASSED")

            else:

                raise AssertionError(
                    "Conflicting receipt was accepted."
                )

            # Test 10: Verify final stored state
            stored = await repository.get_by_razorpay_id(
                razorpay_order_id
            )

            assert stored is not None
            assert stored.id == internal_id
            assert stored.amount == 50000
            assert stored.status == "paid"
            assert stored.attempts == 2

            print("10. Final order consistency: PASSED")

        finally:

            await session.rollback()

    # Test 11: Verify rollback in another session
    async with AsyncSessionLocal() as session:

        repository = OrderRepository(session)

        assert await repository.get_by_razorpay_id(
            razorpay_order_id
        ) is None

        print("11. Synthetic transaction rollback: PASSED")


async def verify_actual_order(
    razorpay_order_id: str,
) -> None:
    """Synchronizes and verifies an existing test-mode order."""

    async with AsyncSessionLocal() as session:

        try:

            order = await synchronize_razorpay_order(
                session,
                razorpay_order_id,
            )

            internal_id = order.id

            await session.commit()

            print("1. Actual Razorpay order fetch: PASSED")
            print("2. Actual order database commit: PASSED")

        except Exception:

            await session.rollback()
            raise

    # Verify committed data using another database session.
    async with AsyncSessionLocal() as session:

        repository = OrderRepository(session)

        stored = await repository.get_by_razorpay_id(
            razorpay_order_id
        )

        assert stored is not None
        assert stored.id == internal_id

        print("3. Committed order retrieval: PASSED")

        print("\nSTORED ORDER")
        print("-" * 60)

        print(f"Internal UUID: {stored.id}")
        print(f"Razorpay order ID: {stored.razorpay_order_id}")
        print(f"Amount: {stored.amount}")
        print(f"Currency: {stored.currency}")
        print(f"Status: {stored.status}")
        print(f"Attempts: {stored.attempts}")

    # Synchronize again to verify duplicate prevention.
    async with AsyncSessionLocal() as session:

        try:

            synchronized = await synchronize_razorpay_order(
                session,
                razorpay_order_id,
            )

            assert synchronized.id == internal_id

            await session.commit()

            print("\n4. Actual order resynchronization: PASSED")

        except Exception:

            await session.rollback()
            raise


async def main(
    actual_order_id: str | None,
) -> None:

    settings = get_api_settings()

    try:

        if settings.app_environment not in {
            "development",
            "testing",
        }:
            raise RuntimeError(
                "Verification is restricted to development "
                "and testing environments."
            )

        print("=" * 60)
        print("RAZORPAY ORDER PERSISTENCE VERIFICATION")
        print("=" * 60)

        print("\nORDER MAPPING TESTS")
        print("-" * 60)

        verify_order_mapping()

        print("\nORDER PERSISTENCE TESTS")
        print("-" * 60)

        await verify_order_persistence()

        if actual_order_id:

            print("\nACTUAL RAZORPAY ORDER TESTS")
            print("-" * 60)

            await verify_actual_order(actual_order_id)

        print("\n" + "=" * 60)
        print("VERIFICATION SUMMARY")
        print("=" * 60)

        print("Order mapping tests: 14/14 PASSED")
        print("Order persistence tests: 11/11 PASSED")

        if actual_order_id:

            print("Actual Razorpay order tests: 4/4 PASSED")
            print("Total tests: 29/29 PASSED")
            print("Actual order persistence: VERIFIED")

        else:

            print("Actual Razorpay order tests: NOT RUN")
            print("Total tests: 25/25 PASSED")

        print("Synthetic test records retained: 0")
        print("All executed verification tests passed.")

    finally:

        await close_database_connection()

        print("Database connections released.")


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--order-id",
        default=None,
        help="Existing Razorpay test-mode order ID.",
    )

    args = parser.parse_args()

    asyncio.run(
        main(args.order_id)
    )