"""Processes durable webhook events and synchronizes payments."""

import logging
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.exceptions import (
    OrderDataConflictError,
    PaymentDataConflictError,
    RazorpayDataMappingError,
    WebhookProcessingError,
)

from app.db.models import WebhookEvent

from app.repositories import WebhookRepository

from app.schemas.webhook import WebhookResponse

from app.services.razorpay_service import (
    database_transaction,
    persist_razorpay_order,
    persist_razorpay_payment,
)

from app.services.outbox_service import outbox_service

from app.services.downtime_state_service import (
    downtime_state_service,
)

from app.services.webhook_mapper import (
    SUPPORTED_EVENTS,
    DOWNTIME_EVENTS,
    WebhookPersistenceData,
)

from app.services.downtime_service import (
    process_downtime_event,
)

from app.services.webhook_deduplication import (
    register_webhook_event,
    lock_webhook_event,
    is_terminal_event,
)

from razorpay_integration.client import client


logger = logging.getLogger(__name__)


async def fetch_order_snapshot(
    razorpay_order_id: str,
) -> dict[str, Any]:
    """Fetches authoritative Razorpay order information."""

    raw_order = await run_in_threadpool(
        client.order.fetch,
        razorpay_order_id,
    )

    if (
        not isinstance(raw_order, dict)
        or raw_order.get("id") != razorpay_order_id
    ):
        raise OrderDataConflictError(
            "Unexpected Razorpay order information."
        )

    return raw_order


async def fetch_payment_snapshot(
    razorpay_payment_id: str,
) -> dict[str, Any]:
    """Fetches authoritative Razorpay payment information."""

    raw_payment = await run_in_threadpool(
        client.payment.fetch,
        razorpay_payment_id,
    )

    if (
        not isinstance(raw_payment, dict)
        or raw_payment.get("id") != razorpay_payment_id
    ):
        raise PaymentDataConflictError(
            "Unexpected Razorpay payment information."
        )

    return raw_payment


async def process_payment_event(
    session: AsyncSession,
    event: WebhookEvent,
) -> None:
    """Synchronizes a payment event and its associated order."""

    if not event.razorpay_payment_id:
        raise RazorpayDataMappingError(
            "Webhook payment identifier is missing."
        )

    raw_payment = await fetch_payment_snapshot(
        event.razorpay_payment_id
    )

    razorpay_order_id = raw_payment.get("order_id")

    if (
        event.razorpay_order_id is not None
        and razorpay_order_id != event.razorpay_order_id
    ):
        raise PaymentDataConflictError(
            "Webhook payment order does not match Razorpay."
        )

    # Validate the authoritative gateway payment state.
    if event.event_type == "payment.captured":

        if raw_payment.get("status") not in {
            "captured",
            "refunded",
        }:
            raise WebhookProcessingError(
                "Gateway payment state is not yet consistent."
            )

    elif event.event_type == "payment.authorized":

        if raw_payment.get("status") not in {
            "authorized",
            "captured",
            "refunded",
        }:
            raise WebhookProcessingError(
                "Gateway payment state is not yet consistent."
            )

    elif event.event_type == "payment.failed":

        if raw_payment.get("status") == "created":
            raise WebhookProcessingError(
                "Gateway payment state is not yet consistent."
            )

    raw_order = None

    # Fetch the associated order when available.
    if razorpay_order_id is not None:

        raw_order = await fetch_order_snapshot(
            razorpay_order_id
        )

    # Exclude unrestricted free-text error descriptions.
    raw_payment = {
        **raw_payment,
        "error_description": None,
    }

    # Persist the authoritative payment information.
    await persist_razorpay_payment(
        session,
        raw_payment,
        raw_order,
    )

    # Create a durable task for confirmed payment failures.
    if (
        event.event_type == "payment.failed"
        and raw_payment.get("status") == "failed"
    ):

        await outbox_service.enqueue_payment_failure(
            session,
            payment_id=raw_payment["id"],
            event_id=event.event_id,
        )


async def process_order_paid_event(
    session: AsyncSession,
    event: WebhookEvent,
) -> None:
    """Synchronizes a paid order and its returned payments."""

    if not event.razorpay_order_id:
        raise RazorpayDataMappingError(
            "Webhook order identifier is missing."
        )

    raw_order = await fetch_order_snapshot(
        event.razorpay_order_id
    )

    if raw_order.get("status") != "paid":
        raise WebhookProcessingError(
            "Gateway order state is not yet consistent."
        )

    collection = await run_in_threadpool(
        client.order.payments,
        event.razorpay_order_id,
    )

    if not isinstance(collection, dict):
        raise RazorpayDataMappingError(
            "Invalid Razorpay payment collection."
        )

    raw_payments = collection.get("items")

    if not isinstance(raw_payments, list):
        raise RazorpayDataMappingError(
            "Invalid Razorpay payment collection."
        )

    if collection.get("count") != len(raw_payments):
        raise RazorpayDataMappingError(
            "Inconsistent Razorpay payment collection."
        )

    payment_ids = set()

    # Validate that all returned payments belong to the order.
    for raw_payment in raw_payments:

        if (
            not isinstance(raw_payment, dict)
            or raw_payment.get("order_id")
            != event.razorpay_order_id
        ):
            raise PaymentDataConflictError(
                "Payment does not belong to the webhook order."
            )

        payment_ids.add(
            raw_payment.get("id")
        )

    # Fetch the event payment if missing from the collection.
    if (
        event.razorpay_payment_id
        and event.razorpay_payment_id not in payment_ids
    ):

        event_payment = await fetch_payment_snapshot(
            event.razorpay_payment_id
        )

        if (
            event_payment.get("order_id")
            != event.razorpay_order_id
        ):
            raise PaymentDataConflictError(
                "Webhook payment does not belong to the order."
            )

        raw_payments = [
            *raw_payments,
            event_payment,
        ]

    # A paid order must have a confirmed captured payment.
    if not any(
        payment.get("status") in {
            "captured",
            "refunded",
        }
        and payment.get("captured") is True
        for payment in raw_payments
    ):
        raise WebhookProcessingError(
            "Paid order has no confirmed captured payment."
        )

    # Persist the order before its associated payments.
    await persist_razorpay_order(
        session,
        raw_order,
    )

    for raw_payment in raw_payments:

        sanitized_payment = {
            **raw_payment,
            "error_description": None,
        }

        await persist_razorpay_payment(
            session,
            sanitized_payment,
        )


async def dispatch_webhook_event(
    session: AsyncSession,
    event: WebhookEvent,
) -> None:
    """Dispatches a supported event to its handler."""

    if event.event_type in {
        "payment.failed",
        "payment.authorized",
        "payment.captured",
    }:

        await process_payment_event(
            session,
            event,
        )

    elif event.event_type == "order.paid":

        await process_order_paid_event(
            session,
            event,
        )

    elif event.event_type in DOWNTIME_EVENTS:

        await process_downtime_event(
            session,
            event,
        )

    else:

        raise RuntimeError(
            "Unsupported event reached the processor."
        )


async def process_persisted_webhook(
    session: AsyncSession,
    event_data: WebhookPersistenceData,
) -> WebhookResponse:
    """Registers, deduplicates and processes a webhook."""

    event_id = event_data["event_id"]
    event_type = event_data["event_type"]

    # Transaction 1: Permanently register the webhook event.
    async with database_transaction(session):

        await register_webhook_event(
            session,
            event_data,
        )

    processing_failed = False
    response: WebhookResponse | None = None

    # Transaction 2: Exclusively process the registered event.
    async with database_transaction(session):

        # Limit waiting time for competing database locks.
        await session.execute(
            text("SET LOCAL lock_timeout = '1500ms'")
        )

        repository = WebhookRepository(session)

        event = await lock_webhook_event(
            session,
            event_id,
        )

        # Previously completed events are duplicates.
        if is_terminal_event(event):

            response = WebhookResponse(
                received=True,
                event_id=event_id,
                event_type=event_type,
                duplicate=True,
                message="Duplicate webhook event ignored.",
            )

        # Persist unsupported events without processing them.
        elif event_type not in SUPPORTED_EVENTS:

            await repository.update_processing_status(
                event_id=event_id,
                status="ignored",
            )

            response = WebhookResponse(
                received=True,
                event_id=event_id,
                event_type=event_type,
                duplicate=False,
                message="Unsupported event ignored.",
            )

        else:

            # Mark the event as processing.
            await repository.update_processing_status(
                event_id=event_id,
                status="processing",
            )

            try:

                # Roll back partial changes without releasing
                # the outer webhook event lock.
                async with session.begin_nested():

                    await dispatch_webhook_event(
                        session,
                        event,
                    )

            except Exception as exc:

                processing_failed = True

                # Store only the exception class.
                await repository.update_processing_status(
                    event_id=event_id,
                    status="failed",
                    processing_error=type(exc).__name__,
                )

                logger.warning(
                    "Webhook processing failed | "
                    "event_id=%s | event_type=%s | error=%s",
                    event_id,
                    event_type,
                    type(exc).__name__,
                )

            else:

                # Mark successful processing as completed.
                await repository.update_processing_status(
                    event_id=event_id,
                    status="processed",
                )

                messages = {
                    "payment.failed":
                        "Payment failed event processed.",

                    "payment.authorized":
                        "Payment authorized event processed.",

                    "payment.captured":
                        "Payment captured event processed.",

                    "order.paid":
                        "Order paid event processed.",

                    "payment.downtime.started":
                        "Downtime started event processed.",

                    "payment.downtime.updated":
                        "Downtime updated event processed.",

                    "payment.downtime.resolved":
                        "Downtime resolved event processed.",
                }

                response = WebhookResponse(
                    received=True,
                    event_id=event_id,
                    event_type=event_type,
                    duplicate=False,
                    message=messages[event_type],
                )

    # Raise the retryable error only after committing
    # the failed event status to PostgreSQL.
    if processing_failed:
        raise WebhookProcessingError()

    if response is None:
        raise RuntimeError(
            "Webhook processing response was not generated."
        )

    # Invalidate downtime cache after PostgreSQL commits.
    if event_type in DOWNTIME_EVENTS:

        try:

            downtime_id = event_data["payload"]["payload"][
                "payment.downtime"
            ]["entity"]["id"]

            await downtime_state_service.invalidate_downtime(
                downtime_id
            )

        except Exception as exc:

            logger.warning(
                "Downtime cache invalidation failed | "
                "event_id=%s | error=%s",
                event_id,
                type(exc).__name__,
            )

    logger.info(
        "Webhook completed | event_id=%s | "
        "event_type=%s | duplicate=%s",
        event_id,
        event_type,
        response.duplicate,
    )

    return response