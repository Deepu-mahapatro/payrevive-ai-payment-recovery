"""Verifies durable webhook storage, processing and retries."""

import asyncio
import hashlib
import hmac
import json
import time

from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import delete, func, select

from app.core.config import get_api_settings

from app.core.exceptions import (
    APIError,
    WebhookProcessingError,
    WebhookEventConflictError,
)

from app.db.models import (
    Order,
    Payment,
    WebhookEvent,
)

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.repositories import WebhookRepository

from app.services.webhook_mapper import (
    map_webhook_event,
    parse_webhook_event,
)

from app.services.webhook_service import (
    verify_webhook_signature,
    process_webhook_event,
)

from app.services.webhook_processor import (
    process_persisted_webhook,
)

from app.services.razorpay_service import (
    persist_razorpay_order,
)


def encode_event(event: dict) -> bytes:

    return json.dumps(
        event,
        separators=(",", ":"),
    ).encode("utf-8")


def build_order() -> dict:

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

    return {
        "id": f"pay_TEST{uuid4().hex}",
        "order_id": order_id,
        "amount": 50000,
        "currency": "INR",
        "status": "failed",
        "captured": False,
        "method": "netbanking",
        "bank": "CNRB",
        "international": False,
        "error_code": "BAD_REQUEST_ERROR",
        "error_description": "Synthetic bank decline",
        "error_source": "bank",
        "error_step": "payment_authorization",
        "error_reason": "payment_failed",
        "created_at": int(time.time()),

        # Deliberately included to verify sanitization.
        "email": "synthetic@example.com",
        "contact": "0000000000",
        "token_id": "synthetic_token",
        "notes": {
            "customer": "Synthetic customer",
        },
    }


def build_event(
    account_id: str,
    payment: dict,
) -> dict:

    return {
        "entity": "event",
        "account_id": account_id,
        "event": "payment.failed",
        "contains": ["payment"],
        "payload": {
            "payment": {
                "entity": payment,
            },
        },
        "created_at": int(time.time()),
    }


def sign_body(
    raw_body: bytes,
    secret: str,
) -> str:

    return hmac.new(
        secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()


def expect_api_error(
    operation,
    expected_status: int,
) -> None:

    try:

        operation()

    except APIError as exc:

        assert exc.status_code == expected_status

        return

    raise AssertionError(
        "Expected API error was not raised."
    )


async def deliver(
    raw_body: bytes,
    event_id: str,
):

    async with AsyncSessionLocal() as session:

        return await process_webhook_event(
            session,
            raw_body,
            event_id,
        )


async def get_event(event_id: str):

    async with AsyncSessionLocal() as session:

        repository = WebhookRepository(session)

        return await repository.get_by_event_id(
            event_id
        )


async def verify_webhooks() -> None:

    settings = get_api_settings()

    account_id = settings.razorpay_account_id

    secret = (
        settings.razorpay_webhook_secret
        .get_secret_value()
    )

    if not account_id or not secret:

        raise RuntimeError(
            "Webhook account and secret must be configured."
        )

    order = build_order()

    payment = build_payment(
        order["id"]
    )

    rollback_order = build_order()

    event = build_event(
        account_id,
        payment,
    )

    raw_body = encode_event(event)

    event_id = f"evt_TEST{uuid4().hex}"

    retry_event_id = f"evt_TEST{uuid4().hex}"

    ignored_event_id = f"evt_TEST{uuid4().hex}"

    concurrent_event_id = f"evt_TEST{uuid4().hex}"

    rejected_event_id = f"evt_TEST{uuid4().hex}"

    captured_event_id = f"evt_TEST{uuid4().hex}"

    authorized_event_id = f"evt_TEST{uuid4().hex}"

    paid_event_id = f"evt_TEST{uuid4().hex}"

    event_ids = [
        event_id,
        retry_event_id,
        ignored_event_id,
        concurrent_event_id,
        rejected_event_id,
        captured_event_id,
        authorized_event_id,
        paid_event_id,
    ]

    order_ids = [
        order["id"],
        rollback_order["id"],
    ]

    payment_ids = [
        payment["id"],
    ]

    try:

        # Test 1
        signature = sign_body(
            raw_body,
            secret,
        )

        verify_webhook_signature(
            raw_body,
            signature,
        )

        print("1. Valid signature verification: PASSED")

        # Test 2
        expect_api_error(
            lambda: verify_webhook_signature(
                raw_body,
                None,
            ),
            400,
        )

        print("2. Missing signature rejection: PASSED")

        # Test 3
        expect_api_error(
            lambda: verify_webhook_signature(
                raw_body,
                "0" * 64,
            ),
            400,
        )

        print("3. Invalid signature rejection: PASSED")

        # Test 4
        expect_api_error(
            lambda: verify_webhook_signature(
                raw_body + b" ",
                signature,
            ),
            400,
        )

        print("4. Modified raw body rejection: PASSED")

        # Test 5
        parsed = parse_webhook_event(
            raw_body
        )

        assert parsed.event == "payment.failed"

        print("5. Webhook envelope validation: PASSED")

        # Test 6
        mapped = map_webhook_event(
            parsed,
            event_id,
            raw_body,
        )

        assert mapped["event_id"] == event_id

        assert (
            mapped["razorpay_payment_id"]
            == payment["id"]
        )

        assert (
            mapped["razorpay_order_id"]
            == order["id"]
        )

        print("6. Webhook persistence mapping: PASSED")

        # Test 7
        stored_entity = (
            mapped["payload"]["payload"]
            ["payment"]["entity"]
        )

        assert not {
            "email",
            "contact",
            "token_id",
            "notes",
            "error_description",
        }.intersection(stored_entity)

        print("7. Sensitive field exclusion: PASSED")

        # Test 8
        assert mapped["payload_hash"] == (
            hashlib.sha256(raw_body).hexdigest()
        )

        print("8. Raw body fingerprint: PASSED")

        # Test 9
        invalid_account = {
            **event,
            "account_id": "acc_UNAUTHORIZED",
        }

        try:

            await deliver(
                encode_event(invalid_account),
                rejected_event_id,
            )

        except APIError as exc:

            assert exc.status_code == 403

        else:

            raise AssertionError(
                "Unexpected account was accepted."
            )

        assert await get_event(
            rejected_event_id
        ) is None

        print("9. Unauthorized account rejection: PASSED")

        # Tests 10-15 use mocked gateway snapshots.
        with (
            patch(
                "app.services.webhook_processor."
                "fetch_payment_snapshot",
                return_value=payment,
            ) as payment_fetch,

            patch(
                "app.services.webhook_processor."
                "fetch_order_snapshot",
                return_value=order,
            ),
        ):

            # Test 10
            response = await deliver(
                raw_body,
                event_id,
            )

            assert response.received is True
            assert response.duplicate is False

            print("10. New webhook processing: PASSED")

            # Test 11
            stored = await get_event(
                event_id
            )

            assert stored is not None
            assert stored.processing_status == "processed"
            assert stored.processed_at is not None

            print("11. Durable event persistence: PASSED")

            # Test 12
            async with AsyncSessionLocal() as session:

                stored_order = await session.scalar(
                    select(Order).where(
                        Order.razorpay_order_id
                        == order["id"]
                    )
                )

                stored_payment = await session.scalar(
                    select(Payment).where(
                        Payment.razorpay_payment_id
                        == payment["id"]
                    )
                )

                assert stored_order is not None
                assert stored_payment is not None

                assert (
                    stored_payment.order_id
                    == stored_order.id
                )

                assert stored_payment.status == "failed"

            print("12. Automatic transaction persistence: PASSED")

            # Test 13
            response = await deliver(
                raw_body,
                event_id,
            )

            assert response.duplicate is True

            assert payment_fetch.await_count == 1

            print("13. Durable duplicate detection: PASSED")

            # Test 14
            changed_event = {
                **event,
                "created_at": event["created_at"] + 1,
            }

            try:

                await deliver(
                    encode_event(changed_event),
                    event_id,
                )

            except WebhookEventConflictError:

                pass

            else:

                raise AssertionError(
                    "Conflicting event ID was accepted."
                )

            print("14. Event ID conflict detection: PASSED")

            # Test 15
            async with AsyncSessionLocal() as session:

                count = await session.scalar(
                    select(func.count())
                    .select_from(WebhookEvent)
                    .where(
                        WebhookEvent.event_id
                        == event_id
                    )
                )

                assert count == 1

            print("15. Duplicate event prevention: PASSED")

        # Test 16
        ignored_event = {
            **event,
            "event": "test.unsupported",
            "payload": {
                "private_data": "not retained",
            },
        }

        ignored_response = await deliver(
            encode_event(ignored_event),
            ignored_event_id,
        )

        assert ignored_response.duplicate is False

        ignored = await get_event(
            ignored_event_id
        )

        assert ignored.processing_status == "ignored"

        assert ignored.payload["payload"] == {}

        print("16. Unsupported event persistence: PASSED")

        # Test 17
        async def failing_handler(
            session,
            stored_event,
        ):

            await persist_razorpay_order(
                session,
                rollback_order,
            )

            raise RuntimeError(
                "Intentional processing failure."
            )

        with patch(
            "app.services.webhook_processor."
            "dispatch_webhook_event",
            side_effect=failing_handler,
        ):

            try:

                await deliver(
                    raw_body,
                    retry_event_id,
                )

            except WebhookProcessingError:

                pass

            else:

                raise AssertionError(
                    "Expected processing failure."
                )

        failed_event = await get_event(
            retry_event_id
        )

        assert failed_event.processing_status == "failed"

        assert (
            failed_event.processing_error
            == "RuntimeError"
        )

        print("17. Persistent processing failure: PASSED")

        # Test 18
        async with AsyncSessionLocal() as session:

            rolled_back = await session.scalar(
                select(Order).where(
                    Order.razorpay_order_id
                    == rollback_order["id"]
                )
            )

            assert rolled_back is None

        print("18. Partial transaction rollback: PASSED")

        # Test 19
        with (
            patch(
                "app.services.webhook_processor."
                "fetch_payment_snapshot",
                return_value=payment,
            ),

            patch(
                "app.services.webhook_processor."
                "fetch_order_snapshot",
                return_value=order,
            ),
        ):

            response = await deliver(
                raw_body,
                retry_event_id,
            )

            assert response.duplicate is False

        retried = await get_event(
            retry_event_id
        )

        assert retried.processing_status == "processed"

        assert retried.processing_error is None

        print("19. Failed event retry: PASSED")

        # Test 20
        with (
            patch(
                "app.services.webhook_processor."
                "fetch_payment_snapshot",
                return_value=payment,
            ) as concurrent_fetch,

            patch(
                "app.services.webhook_processor."
                "fetch_order_snapshot",
                return_value=order,
            ),
        ):

            responses = await asyncio.gather(
                deliver(
                    raw_body,
                    concurrent_event_id,
                ),

                deliver(
                    raw_body,
                    concurrent_event_id,
                ),
            )

            assert sorted(
                response.duplicate
                for response in responses
            ) == [False, True]

            assert concurrent_fetch.await_count == 1

        print("20. Concurrent event deduplication: PASSED")

        # Test 21
        authorized_payment = {
            **payment,
            "status": "authorized",
            "captured": False,
            "error_code": None,
            "error_source": None,
            "error_step": None,
            "error_reason": None,
        }

        authorized_event = {
            **build_event(
                account_id,
                authorized_payment,
            ),
            "event": "payment.authorized",
        }

        with (
            patch(
                "app.services.webhook_processor."
                "fetch_payment_snapshot",
                return_value=authorized_payment,
            ),

            patch(
                "app.services.webhook_processor."
                "fetch_order_snapshot",
                return_value=order,
            ),
        ):

            await deliver(
                encode_event(authorized_event),
                authorized_event_id,
            )

        async with AsyncSessionLocal() as session:

            stored_payment = await session.scalar(
                select(Payment).where(
                    Payment.razorpay_payment_id
                    == payment["id"]
                )
            )

            assert stored_payment.status == "authorized"

        print("21. Authorized event processing: PASSED")

        # Test 22
        captured_payment = {
            **authorized_payment,
            "status": "captured",
            "captured": True,
        }

        paid_order = {
            **order,
            "status": "paid",
            "amount_paid": 50000,
            "amount_due": 0,
        }

        captured_event = {
            **build_event(
                account_id,
                captured_payment,
            ),
            "event": "payment.captured",
        }

        with (
            patch(
                "app.services.webhook_processor."
                "fetch_payment_snapshot",
                return_value=captured_payment,
            ),

            patch(
                "app.services.webhook_processor."
                "fetch_order_snapshot",
                return_value=paid_order,
            ),
        ):

            await deliver(
                encode_event(captured_event),
                captured_event_id,
            )

        async with AsyncSessionLocal() as session:

            stored_payment = await session.scalar(
                select(Payment).where(
                    Payment.razorpay_payment_id
                    == payment["id"]
                )
            )

            assert stored_payment.status == "captured"
            assert stored_payment.captured is True

        print("22. Captured event processing: PASSED")

        # Test 23
        paid_event = {
            "entity": "event",
            "account_id": account_id,
            "event": "order.paid",
            "contains": [
                "order",
                "payment",
            ],
            "payload": {
                "order": {
                    "entity": paid_order,
                },
                "payment": {
                    "entity": captured_payment,
                },
            },
            "created_at": int(time.time()),
        }

        with (
            patch(
                "app.services.webhook_processor."
                "fetch_order_snapshot",
                return_value=paid_order,
            ),

            patch(
                "app.services.webhook_processor."
                "client.order.payments",
                return_value={
                    "count": 1,
                    "items": [captured_payment],
                },
            ),
        ):

            await deliver(
                encode_event(paid_event),
                paid_event_id,
            )

        async with AsyncSessionLocal() as session:

            stored_order = await session.scalar(
                select(Order).where(
                    Order.razorpay_order_id
                    == order["id"]
                )
            )

            assert stored_order.status == "paid"
            assert stored_order.amount_due == 0

        print("23. Paid order event processing: PASSED")

        # Test 24
        async with AsyncSessionLocal() as session:

            count = await session.scalar(
                select(func.count())
                .select_from(Payment)
                .where(
                    Payment.razorpay_payment_id
                    == payment["id"]
                )
            )

            assert count == 1

        print("24. Payment synchronization integrity: PASSED")

    finally:

        # Delete only records generated by this execution.
        async with AsyncSessionLocal() as session:

            async with session.begin():

                await session.execute(
                    delete(WebhookEvent).where(
                        WebhookEvent.event_id.in_(
                            event_ids
                        )
                    )
                )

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

    # Test 25
    async with AsyncSessionLocal() as session:

        event_count = await session.scalar(
            select(func.count())
            .select_from(WebhookEvent)
            .where(
                WebhookEvent.event_id.in_(
                    event_ids
                )
            )
        )

        payment_count = await session.scalar(
            select(func.count())
            .select_from(Payment)
            .where(
                Payment.razorpay_payment_id.in_(
                    payment_ids
                )
            )
        )

        order_count = await session.scalar(
            select(func.count())
            .select_from(Order)
            .where(
                Order.razorpay_order_id.in_(
                    order_ids
                )
            )
        )

        assert event_count == 0
        assert payment_count == 0
        assert order_count == 0

    print("25. Synthetic record cleanup: PASSED")


async def main() -> None:

    settings = get_api_settings()

    try:

        if settings.app_environment not in {
            "development",
            "testing",
        }:

            raise RuntimeError(
                "Webhook verification is restricted "
                "to development and testing."
            )

        print("=" * 60)
        print("DURABLE WEBHOOK PERSISTENCE VERIFICATION")
        print("=" * 60)

        await verify_webhooks()

        print("\n" + "=" * 60)
        print("VERIFICATION SUMMARY")
        print("=" * 60)

        print("Total webhook tests: 25/25 PASSED")
        print("Signature verification: VERIFIED")
        print("Payload sanitization: VERIFIED")
        print("Account validation: VERIFIED")
        print("Durable deduplication: VERIFIED")
        print("Concurrent processing protection: VERIFIED")
        print("Failed event retry: VERIFIED")
        print("Transaction rollback: VERIFIED")
        print("Order and payment persistence: VERIFIED")
        print("Synthetic test records retained: 0")
        print("All webhook verification tests passed.")

    finally:

        await close_database_connection()

        print("Database connections released.")


if __name__ == "__main__":

    asyncio.run(main())