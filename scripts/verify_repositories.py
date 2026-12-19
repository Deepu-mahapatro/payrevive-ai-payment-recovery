"""Verifies all database repositories and transaction behavior."""

import asyncio
import hashlib
import json

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import WebhookEventConflictError

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.repositories import (
    OrderRepository,
    PaymentRepository,
    WebhookRepository,
)


# ------------------------------------------------------------
# Test helpers
# ------------------------------------------------------------

def passed(number: int, name: str) -> None:
    print(f"{number}. {name}: PASSED")


def calculate_hash(payload: dict) -> str:
    raw_body = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    return hashlib.sha256(raw_body).hexdigest()


def build_order_data(test_id: str) -> dict:
    return {
        "razorpay_order_id": f"order_TEST_{test_id}",
        "receipt": f"test_{test_id}",
        "amount": 50000,
        "amount_paid": 0,
        "amount_due": 50000,
        "currency": "INR",
        "status": "created",
        "attempts": 0,
        "razorpay_created_at": datetime.now(timezone.utc),
    }


def build_payment_data(
    test_id: str,
    order_id=None,
) -> dict:
    return {
        "razorpay_payment_id": f"pay_TEST_{test_id}",
        "order_id": order_id,
        "amount": 50000,
        "currency": "INR",
        "method": "netbanking",
        "status": "failed",
        "captured": False,
        "bank": "CNRB",
        "international": False,
        "error_code": "BAD_REQUEST_ERROR",
        "error_description": "Payment declined by bank",
        "error_source": "bank",
        "error_step": "payment_authorization",
        "error_reason": "payment_failed",
        "razorpay_created_at": datetime.now(timezone.utc),
    }


def build_webhook_data(
    test_id: str,
    order_id: str | None = None,
    payment_id: str | None = None,
) -> dict:

    order_id = order_id or f"order_TEST_{test_id}"
    payment_id = payment_id or f"pay_TEST_{test_id}"

    created_at = datetime.now(timezone.utc)

    payload = {
        "entity": "event",
        "account_id": "acc_TEST_REPOSITORY",
        "event": "payment.failed",
        "contains": ["payment"],
        "payload": {
            "payment": {
                "entity": {
                    "id": payment_id,
                    "order_id": order_id,
                    "amount": 50000,
                    "currency": "INR",
                    "status": "failed",
                    "method": "netbanking",
                    "captured": False,
                    "error_reason": "payment_failed",
                }
            }
        },
        "created_at": int(created_at.timestamp()),
    }

    return {
        "event_id": f"evt_TEST_{test_id}",
        "account_id": "acc_TEST_REPOSITORY",
        "event_type": "payment.failed",
        "payload": payload,
        "payload_hash": calculate_hash(payload),
        "event_created_at": created_at,
        "razorpay_order_id": order_id,
        "razorpay_payment_id": payment_id,
    }


async def expect_integrity_error(
    session: AsyncSession,
    operation,
    expected_sqlstate: str,
) -> None:
    """Verifies database constraints using a savepoint."""

    try:
        async with session.begin_nested():
            await operation()

    except IntegrityError as exc:
        actual_sqlstate = getattr(
            exc.orig,
            "sqlstate",
            None,
        )

        assert actual_sqlstate == expected_sqlstate, (
            f"Expected SQLSTATE {expected_sqlstate}, "
            f"received {actual_sqlstate}"
        )

    else:
        raise AssertionError(
            f"Expected database error {expected_sqlstate}."
        )


async def expect_value_error(operation) -> None:

    try:
        await operation()

    except ValueError:
        return

    raise AssertionError("Expected ValueError.")


# ------------------------------------------------------------
# Repository architecture verification
# ------------------------------------------------------------

async def verify_architecture() -> int:

    async with AsyncSessionLocal() as session:

        assert isinstance(session, AsyncSession)

        passed(1, "Asynchronous database session")

        orders = OrderRepository(session)
        payments = PaymentRepository(session)
        webhooks = WebhookRepository(session)

        assert isinstance(orders, OrderRepository)

        passed(2, "Order repository initialization")

        assert isinstance(payments, PaymentRepository)

        passed(3, "Payment repository initialization")

        assert isinstance(webhooks, WebhookRepository)

        passed(4, "Webhook repository initialization")

        assert orders.session is session
        assert payments.session is session
        assert webhooks.session is session

        passed(5, "Shared database session")

        result = await session.execute(
            text("SELECT 1")
        )

        assert result.scalar_one() == 1

        passed(6, "Database connectivity")

        result = await session.execute(
            text(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                AND table_name IN (
                    'orders',
                    'payments',
                    'webhook_events'
                )
                """
            )
        )

        assert set(result.scalars().all()) == {
            "orders",
            "payments",
            "webhook_events",
        }

        passed(7, "Required database tables")

    return 7


# ------------------------------------------------------------
# Order repository verification
# ------------------------------------------------------------

async def verify_order_repository() -> int:

    test_id = uuid4().hex

    data = build_order_data(test_id)

    first_order_id = data["razorpay_order_id"]
    second_order_id = f"order_SECOND_{test_id}"

    async with AsyncSessionLocal() as session:

        repository = OrderRepository(session)

        try:
            initial_count = await repository.count_orders()

            initial_attempted_count = (
                await repository.count_orders(
                    status="attempted"
                )
            )

            # 1. Create order
            order = await repository.create(**data)

            internal_id = order.id

            assert internal_id is not None
            assert order.amount == 50000
            assert order.status == "created"

            passed(1, "Create order")

            # 2. Retrieve by internal UUID
            fetched = await repository.get_by_id(
                internal_id
            )

            assert fetched is not None
            assert fetched.id == internal_id

            passed(2, "Get order by UUID")

            # 3. Retrieve by Razorpay ID
            fetched = await repository.get_by_razorpay_id(
                first_order_id
            )

            assert fetched is not None
            assert fetched.id == internal_id

            passed(3, "Get order by Razorpay ID")

            # 4. Missing order
            assert await repository.get_by_razorpay_id(
                f"order_MISSING_{test_id}"
            ) is None

            passed(4, "Missing order handling")

            # 5. Update existing order
            updated = await repository.upsert(
                **{
                    **data,
                    "status": "attempted",
                    "attempts": 1,
                }
            )

            assert updated.id == internal_id
            assert updated.status == "attempted"
            assert updated.attempts == 1

            passed(5, "Upsert existing order")

            # 6. Insert using upsert
            second_order = await repository.upsert(
                **{
                    **data,
                    "razorpay_order_id": second_order_id,
                    "receipt": f"second_{test_id}",
                }
            )

            assert second_order.id != internal_id

            passed(6, "Upsert new order")

            # 7. Count orders
            assert await repository.count_orders() == (
                initial_count + 2
            )

            passed(7, "Count orders")

            # 8. Status filtering
            records = await repository.list_orders(
                status="attempted",
                limit=100,
            )

            assert all(
                item.status == "attempted"
                for item in records
            )

            assert any(
                item.id == internal_id
                for item in records
            )

            passed(8, "Status filtering")

            # 9. Filtered count
            assert await repository.count_orders(
                status="attempted"
            ) == initial_attempted_count + 1

            passed(9, "Filtered count")

            # 10. Pagination
            page_one = await repository.list_orders(
                limit=1,
                offset=0,
            )

            page_two = await repository.list_orders(
                limit=1,
                offset=1,
            )

            assert len(page_one) == 1
            assert len(page_two) == 1
            assert page_one[0].id != page_two[0].id

            passed(10, "Pagination")

            # 11. Duplicate rejection
            await expect_integrity_error(
                session,
                lambda: repository.create(**data),
                "23505",
            )

            passed(11, "Duplicate order rejection")

            # 12. Invalid amount
            await expect_integrity_error(
                session,
                lambda: repository.create(
                    **{
                        **data,
                        "razorpay_order_id": (
                            f"order_INVALID_{test_id}"
                        ),
                        "amount": -500,
                    }
                ),
                "23514",
            )

            passed(12, "Invalid amount rejection")

            # 13. Invalid limit
            await expect_value_error(
                lambda: repository.list_orders(limit=0)
            )

            passed(13, "Invalid limit rejection")

            # 14. Invalid offset
            await expect_value_error(
                lambda: repository.list_orders(offset=-1)
            )

            passed(14, "Invalid offset rejection")

            # 15. Update paid order
            paid = await repository.upsert(
                **{
                    **data,
                    "status": "paid",
                    "amount_paid": 50000,
                    "amount_due": 0,
                    "attempts": 2,
                }
            )

            assert paid.id == internal_id
            assert paid.status == "paid"
            assert paid.amount_paid == 50000
            assert paid.amount_due == 0
            assert paid.attempts == 2

            passed(15, "Paid order update")

        finally:
            await session.rollback()

    # 16. Verify rollback
    async with AsyncSessionLocal() as session:

        repository = OrderRepository(session)

        assert await repository.get_by_razorpay_id(
            first_order_id
        ) is None

        assert await repository.get_by_razorpay_id(
            second_order_id
        ) is None

        passed(16, "Transaction rollback")

    return 16


# ------------------------------------------------------------
# Payment repository verification
# ------------------------------------------------------------

async def verify_payment_repository() -> int:

    test_id = uuid4().hex

    order_data = build_order_data(
        f"PAYMENT_{test_id}"
    )

    failed_id = f"pay_FAILED_{test_id}"
    success_id = f"pay_SUCCESS_{test_id}"
    unlinked_id = f"pay_UNLINKED_{test_id}"

    async with AsyncSessionLocal() as session:

        orders = OrderRepository(session)
        repository = PaymentRepository(session)

        try:
            initial_count = await repository.count_payments()

            initial_failed = await repository.count_payments(
                status="failed"
            )

            initial_netbanking = (
                await repository.count_payments(
                    method="netbanking"
                )
            )

            initial_combined = (
                await repository.count_payments(
                    status="failed",
                    method="netbanking",
                )
            )

            order = await orders.create(**order_data)

            order_uuid = order.id

            failed_data = {
                **build_payment_data(
                    test_id,
                    order_uuid,
                ),
                "razorpay_payment_id": failed_id,
            }

            success_data = {
                "razorpay_payment_id": success_id,
                "order_id": order_uuid,
                "amount": 50000,
                "currency": "INR",
                "method": "card",
                "status": "authorized",
                "captured": False,
                "card_network": "MasterCard",
                "card_type": "credit",
                "card_issuer": "UTIB",
                "international": False,
                "razorpay_created_at": datetime.now(
                    timezone.utc
                ),
            }

            # 1. Create failed payment
            failed = await repository.create(
                **failed_data
            )

            failed_uuid = failed.id

            assert failed_uuid is not None
            assert failed.status == "failed"
            assert failed.captured is False
            assert failed.amount == 50000

            passed(1, "Create failed payment")

            # 2. Failure metadata
            assert failed.method == "netbanking"
            assert failed.bank == "CNRB"
            assert failed.error_code == "BAD_REQUEST_ERROR"
            assert failed.error_description == (
                "Payment declined by bank"
            )
            assert failed.error_source == "bank"
            assert failed.error_step == "payment_authorization"
            assert failed.error_reason == "payment_failed"

            passed(2, "Failure metadata storage")

            # 3. Retrieve by UUID
            fetched = await repository.get_by_id(
                failed_uuid
            )

            assert fetched is not None
            assert fetched.id == failed_uuid

            passed(3, "Get payment by UUID")

            # 4. Retrieve by Razorpay ID
            fetched = await repository.get_by_razorpay_id(
                failed_id
            )

            assert fetched is not None
            assert fetched.id == failed_uuid

            passed(4, "Get payment by Razorpay ID")

            # 5. Missing payment
            assert await repository.get_by_razorpay_id(
                f"pay_MISSING_{test_id}"
            ) is None

            passed(5, "Missing payment handling")

            # 6. Insert using upsert
            authorized = await repository.upsert(
                **success_data
            )

            success_uuid = authorized.id

            assert success_uuid is not None
            assert success_uuid != failed_uuid
            assert authorized.status == "authorized"
            assert authorized.captured is False

            passed(6, "Upsert new payment")

            # 7. Update captured payment
            captured = await repository.upsert(
                **{
                    **success_data,
                    "status": "captured",
                    "captured": True,
                }
            )

            assert captured.id == success_uuid
            assert captured.status == "captured"
            assert captured.captured is True

            passed(7, "Upsert existing payment")

            # 8. Card metadata
            assert captured.card_network == "MasterCard"
            assert captured.card_type == "credit"
            assert captured.card_issuer == "UTIB"
            assert captured.international is False

            passed(8, "Card metadata storage")

            # 9. Payments by order
            records = await repository.get_by_order_id(
                order_uuid
            )

            assert len(records) == 2

            assert {item.id for item in records} == {
                failed_uuid,
                success_uuid,
            }

            passed(9, "Payments by order UUID")

            # 10. Foreign key relationship
            assert all(
                item.order_id == order_uuid
                for item in records
            )

            passed(10, "Order-payment relationship")

            # 11. Count payments
            assert await repository.count_payments() == (
                initial_count + 2
            )

            passed(11, "Count payments")

            # 12. Status filter
            records = await repository.list_payments(
                status="failed",
                limit=100,
            )

            assert all(
                item.status == "failed"
                for item in records
            )

            assert any(
                item.id == failed_uuid
                for item in records
            )

            assert await repository.count_payments(
                status="failed"
            ) == initial_failed + 1

            passed(12, "Status filtering")

            # 13. Method filter
            records = await repository.list_payments(
                method="netbanking",
                limit=100,
            )

            assert all(
                item.method == "netbanking"
                for item in records
            )

            assert any(
                item.id == failed_uuid
                for item in records
            )

            assert await repository.count_payments(
                method="netbanking"
            ) == initial_netbanking + 1

            passed(13, "Method filtering")

            # 14. Combined filters
            records = await repository.list_payments(
                status="failed",
                method="netbanking",
                limit=100,
            )

            assert all(
                item.status == "failed"
                and item.method == "netbanking"
                for item in records
            )

            assert any(
                item.id == failed_uuid
                for item in records
            )

            passed(14, "Combined filtering")

            # 15. Filtered count
            assert await repository.count_payments(
                status="failed",
                method="netbanking",
            ) == initial_combined + 1

            passed(15, "Filtered count")

            # 16. Pagination
            page_one = await repository.list_payments(
                limit=1,
                offset=0,
            )

            page_two = await repository.list_payments(
                limit=1,
                offset=1,
            )

            assert len(page_one) == 1
            assert len(page_two) == 1
            assert page_one[0].id != page_two[0].id

            passed(16, "Pagination")

            # 17. Duplicate payment rejection
            await expect_integrity_error(
                session,
                lambda: repository.create(**failed_data),
                "23505",
            )

            passed(17, "Duplicate payment rejection")

            # 18. Invalid amount
            await expect_integrity_error(
                session,
                lambda: repository.create(
                    **{
                        **failed_data,
                        "razorpay_payment_id": (
                            f"pay_INVALID_{test_id}"
                        ),
                        "amount": -500,
                    }
                ),
                "23514",
            )

            passed(18, "Invalid amount rejection")

            # 19. Invalid foreign key
            await expect_integrity_error(
                session,
                lambda: repository.create(
                    **{
                        **failed_data,
                        "razorpay_payment_id": (
                            f"pay_BAD_FK_{test_id}"
                        ),
                        "order_id": uuid4(),
                    }
                ),
                "23503",
            )

            passed(19, "Invalid foreign key rejection")

            # 20. Invalid limit
            await expect_value_error(
                lambda: repository.list_payments(limit=0)
            )

            passed(20, "Invalid limit rejection")

            # 21. Invalid offset
            await expect_value_error(
                lambda: repository.list_payments(offset=-1)
            )

            passed(21, "Invalid offset rejection")

            # 22. Nullable order relationship
            unlinked = await repository.create(
                **{
                    **failed_data,
                    "razorpay_payment_id": unlinked_id,
                    "order_id": None,
                }
            )

            unlinked_uuid = unlinked.id

            assert unlinked.order_id is None

            passed(22, "Nullable order relationship")

            # 23. Link payment to existing order
            linked = await repository.upsert(
                **{
                    **failed_data,
                    "razorpay_payment_id": unlinked_id,
                    "order_id": order_uuid,
                }
            )

            assert linked.id == unlinked_uuid
            assert linked.order_id == order_uuid

            passed(23, "Existing payment order linking")

            # 24. Preserve existing metadata
            updated = await repository.upsert(
                razorpay_payment_id=success_id,
                amount=50000,
                currency="INR",
                status="captured",
                captured=True,
                razorpay_created_at=success_data[
                    "razorpay_created_at"
                ],
            )

            assert updated.id == success_uuid
            assert updated.order_id == order_uuid
            assert updated.method == "card"
            assert updated.card_network == "MasterCard"
            assert updated.card_type == "credit"
            assert updated.card_issuer == "UTIB"

            passed(24, "Existing metadata preservation")

            # 25. Referenced order deletion restriction
            await expect_integrity_error(
                session,
                lambda: session.execute(
                    text(
                        """
                        DELETE FROM public.orders
                        WHERE id = :order_id
                        """
                    ),
                    {"order_id": order_uuid},
                ),
                "23503",
            )

            passed(
                25,
                "Referenced order deletion rejected",
            )

        finally:
            await session.rollback()

    # 26. Verify rollback
    async with AsyncSessionLocal() as session:

        repository = PaymentRepository(session)
        orders = OrderRepository(session)

        for payment_id in (
            failed_id,
            success_id,
            unlinked_id,
        ):
            assert await repository.get_by_razorpay_id(
                payment_id
            ) is None

        assert await orders.get_by_razorpay_id(
            order_data["razorpay_order_id"]
        ) is None

        passed(26, "Transaction rollback")

    return 26


# ------------------------------------------------------------
# Webhook repository verification
# ------------------------------------------------------------

async def verify_webhook_repository() -> int:

    test_id = uuid4().hex

    data = build_webhook_data(test_id)

    event_id = data["event_id"]

    second_data = build_webhook_data(
        f"SECOND_{test_id}"
    )

    second_event_id = second_data["event_id"]

    async with AsyncSessionLocal() as session:

        repository = WebhookRepository(session)

        try:
            # 1. Create webhook
            event = await repository.create(**data)

            internal_id = event.id

            assert internal_id is not None
            assert event.event_id == event_id
            assert event.processing_status == "received"

            passed(1, "Create webhook event")

            # 2. JSONB payload
            assert event.payload == data["payload"]

            passed(2, "JSONB payload storage")

            # 3. Payload hash
            assert event.payload_hash == data["payload_hash"]
            assert len(event.payload_hash) == 64

            passed(3, "Payload hash storage")

            # 4. Retrieve event
            fetched = await repository.get_by_event_id(
                event_id
            )

            assert fetched is not None
            assert fetched.id == internal_id

            passed(4, "Get webhook by event ID")

            # 5. Existing event
            assert await repository.exists(event_id)

            passed(5, "Existing event detection")

            # 6. Missing event
            missing_id = f"evt_MISSING_{test_id}"

            assert not await repository.exists(missing_id)

            assert await repository.get_by_event_id(
                missing_id
            ) is None

            passed(6, "Missing event handling")

            # 7. Insert if absent
            inserted, is_new = (
                await repository.insert_if_absent(
                    **second_data
                )
            )

            second_uuid = inserted.id

            assert is_new is True
            assert second_uuid is not None
            assert second_uuid != internal_id

            passed(7, "Atomic new event insertion")

            # 8. Duplicate prevention
            duplicate, is_new = (
                await repository.insert_if_absent(
                    **second_data
                )
            )

            assert is_new is False
            assert duplicate.id == second_uuid

            passed(8, "Atomic duplicate prevention")

            # 9. Conflicting event payload
            changed_payload = {
                **second_data["payload"],
                "test_conflict": True,
            }

            try:
                await repository.insert_if_absent(
                    **{
                        **second_data,
                        "payload": changed_payload,
                        "payload_hash": calculate_hash(
                            changed_payload
                        ),
                    }
                )

            except WebhookEventConflictError:
                passed(9, "Event ID conflict rejection")

            else:
                raise AssertionError(
                    "Conflicting event was accepted."
                )

            # 10. Processing status
            processing = (
                await repository.update_processing_status(
                    event_id,
                    status="processing",
                )
            )

            assert processing is not None
            assert processing.processing_status == "processing"
            assert processing.processed_at is None

            passed(10, "Processing status update")

            # 11. Processed status
            processed = (
                await repository.update_processing_status(
                    event_id,
                    status="processed",
                )
            )

            assert processed is not None
            assert processed.processing_status == "processed"
            assert processed.processed_at is not None
            assert processed.processing_error is None

            passed(11, "Processed status update")

            # 12. Failed status
            failed = (
                await repository.update_processing_status(
                    second_event_id,
                    status="failed",
                    processing_error="Synthetic test failure",
                )
            )

            assert failed is not None
            assert failed.processing_status == "failed"
            assert failed.processed_at is not None
            assert failed.processing_error == (
                "Synthetic test failure"
            )

            passed(12, "Failed status and error storage")

            # 13. Retry status
            retried = (
                await repository.update_processing_status(
                    second_event_id,
                    status="processing",
                )
            )

            assert retried is not None
            assert retried.processing_status == "processing"
            assert retried.processing_error is None
            assert retried.processed_at is None

            passed(13, "Retry status reset")

            # 14. Ignored status
            ignored = (
                await repository.update_processing_status(
                    second_event_id,
                    status="ignored",
                )
            )

            assert ignored is not None
            assert ignored.processing_status == "ignored"
            assert ignored.processed_at is not None

            passed(14, "Ignored status update")

            # 15. Invalid status
            await expect_value_error(
                lambda: repository.update_processing_status(
                    event_id,
                    status="invalid",
                )
            )

            passed(15, "Invalid status rejection")

            # 16. Invalid error assignment
            await expect_value_error(
                lambda: repository.update_processing_status(
                    event_id,
                    status="processed",
                    processing_error="Unexpected error",
                )
            )

            passed(16, "Invalid error assignment rejection")

            # 17. Update missing event
            missing = (
                await repository.update_processing_status(
                    missing_id,
                    status="processed",
                )
            )

            assert missing is None

            passed(17, "Missing event update handling")

            # 18. Duplicate unique constraint
            await expect_integrity_error(
                session,
                lambda: repository.create(**data),
                "23505",
            )

            passed(18, "Duplicate event constraint")

            # 19. Invalid hash constraint
            await expect_integrity_error(
                session,
                lambda: repository.create(
                    **{
                        **data,
                        "event_id": f"evt_BAD_HASH_{test_id}",
                        "payload_hash": "invalid_hash",
                    }
                ),
                "23514",
            )

            passed(19, "Invalid hash constraint")

            # 20. Invalid database status constraint
            await expect_integrity_error(
                session,
                lambda: session.execute(
                    text(
                        """
                        UPDATE public.webhook_events
                        SET processing_status = 'invalid'
                        WHERE event_id = :event_id
                        """
                    ),
                    {"event_id": event_id},
                ),
                "23514",
            )

            passed(20, "Database status constraint")

        finally:
            await session.rollback()

    # 21. Verify rollback
    async with AsyncSessionLocal() as session:

        repository = WebhookRepository(session)

        assert not await repository.exists(event_id)

        assert not await repository.exists(
            second_event_id
        )

        passed(21, "Transaction rollback")

    return 21


# ------------------------------------------------------------
# Combined repository integration verification
# ------------------------------------------------------------

async def verify_combined_repositories() -> int:

    test_id = uuid4().hex

    order_data = build_order_data(
        f"COMBINED_{test_id}"
    )

    external_order_id = order_data[
        "razorpay_order_id"
    ]

    external_payment_id = f"pay_COMBINED_{test_id}"

    webhook_data = build_webhook_data(
        f"COMBINED_{test_id}",
        order_id=external_order_id,
        payment_id=external_payment_id,
    )

    event_id = webhook_data["event_id"]

    async with AsyncSessionLocal() as session:

        orders = OrderRepository(session)
        payments = PaymentRepository(session)
        webhooks = WebhookRepository(session)

        try:
            # 1. Create order
            order = await orders.create(**order_data)

            order_uuid = order.id

            assert order_uuid is not None

            passed(1, "Combined order insertion")

            # 2. Create associated payment
            payment = await payments.create(
                **{
                    **build_payment_data(
                        test_id,
                        order_uuid,
                    ),
                    "razorpay_payment_id": (
                        external_payment_id
                    ),
                }
            )

            payment_uuid = payment.id

            assert payment.order_id == order_uuid

            passed(2, "Combined payment insertion")

            # 3. Create associated webhook
            event, is_new = (
                await webhooks.insert_if_absent(
                    **webhook_data
                )
            )

            assert is_new is True
            assert event.razorpay_order_id == external_order_id

            assert event.razorpay_payment_id == (
                external_payment_id
            )

            passed(3, "Combined webhook insertion")

            # 4. Update order after failed payment
            updated_order = await orders.upsert(
                **{
                    **order_data,
                    "status": "attempted",
                    "attempts": 1,
                }
            )

            assert updated_order.id == order_uuid
            assert updated_order.status == "attempted"

            passed(4, "Combined order state update")

            # 5. Mark webhook processed
            processed = (
                await webhooks.update_processing_status(
                    event_id,
                    status="processed",
                )
            )

            assert processed is not None
            assert processed.processing_status == "processed"

            passed(5, "Combined webhook processing")

            # 6. Duplicate event must preserve existing state
            duplicate, is_new = (
                await webhooks.insert_if_absent(
                    **webhook_data
                )
            )

            assert is_new is False
            assert duplicate.id == processed.id

            assert duplicate.processing_status == (
                "processed"
            )

            passed(6, "Processed duplicate preservation")

            # 7. Verify cross-repository consistency
            stored_order = await orders.get_by_razorpay_id(
                external_order_id
            )

            stored_payment = (
                await payments.get_by_razorpay_id(
                    external_payment_id
                )
            )

            stored_event = await webhooks.get_by_event_id(
                event_id
            )

            assert stored_order is not None
            assert stored_payment is not None
            assert stored_event is not None

            assert stored_order.id == order_uuid
            assert stored_payment.id == payment_uuid

            assert stored_payment.order_id == (
                stored_order.id
            )

            assert stored_event.razorpay_order_id == (
                stored_order.razorpay_order_id
            )

            assert stored_event.razorpay_payment_id == (
                stored_payment.razorpay_payment_id
            )

            passed(7, "Cross-repository data consistency")

            # 8. Verify transaction isolation
            async with AsyncSessionLocal() as other_session:

                other_orders = OrderRepository(
                    other_session
                )

                other_payments = PaymentRepository(
                    other_session
                )

                other_webhooks = WebhookRepository(
                    other_session
                )

                assert await other_orders.get_by_razorpay_id(
                    external_order_id
                ) is None

                assert (
                    await other_payments.get_by_razorpay_id(
                        external_payment_id
                    )
                ) is None

                assert not await other_webhooks.exists(
                    event_id
                )

            passed(8, "Uncommitted transaction isolation")

        finally:
            await session.rollback()

    # 9. Verify atomic rollback of all three repositories
    async with AsyncSessionLocal() as session:

        orders = OrderRepository(session)
        payments = PaymentRepository(session)
        webhooks = WebhookRepository(session)

        assert await orders.get_by_razorpay_id(
            external_order_id
        ) is None

        assert await payments.get_by_razorpay_id(
            external_payment_id
        ) is None

        assert not await webhooks.exists(event_id)

        passed(9, "Combined atomic transaction rollback")

    return 9


# ------------------------------------------------------------
# Main verification runner
# ------------------------------------------------------------

async def verify_repositories() -> None:

    print("=" * 60)
    print("FINAL REPOSITORY VERIFICATION")
    print("=" * 60)

    results = {}

    try:
        test_suites = [
            (
                "Repository architecture",
                verify_architecture,
                7,
            ),
            (
                "Order repository",
                verify_order_repository,
                16,
            ),
            (
                "Payment repository",
                verify_payment_repository,
                26,
            ),
            (
                "Webhook repository",
                verify_webhook_repository,
                21,
            ),
            (
                "Combined integration",
                verify_combined_repositories,
                9,
            ),
        ]

        for name, test_function, expected in test_suites:

            print(f"\n{name.upper()} TESTS")
            print("-" * 60)

            actual = await test_function()

            assert actual == expected

            results[name] = actual

        total_tests = sum(results.values())

        print("\n" + "=" * 60)
        print("FINAL VERIFICATION SUMMARY")
        print("=" * 60)

        for name, count in results.items():
            print(f"{name}: {count}/{count} PASSED")

        print("-" * 60)

        print("Repository classes: 3")
        print("Order repository methods: 6")
        print("Payment repository methods: 7")
        print("Webhook repository methods: 5")
        print("Total repository methods: 18")

        print(f"Total tests: {total_tests}/{total_tests} PASSED")

        print("Synthetic test records retained: 0")
        print("All repository verification tests passed.")

    except Exception as exc:

        print("\nREPOSITORY VERIFICATION FAILED")
        print(f"Error type: {type(exc).__name__}")

        raise

    finally:

        await close_database_connection()

        print("Database connections released.")


if __name__ == "__main__":
    asyncio.run(verify_repositories())