"""Validates and sanitizes Razorpay webhook payloads."""

import hashlib

from datetime import datetime, timezone
from typing import Any, TypedDict

from pydantic import ValidationError

from app.core.exceptions import InvalidWebhookPayloadError

from app.schemas.webhook import (
    RazorpayWebhookEvent,
    WebhookDowntimeEntity,
)

from app.services.razorpay_mapper import (
    RazorpayOrderData,
    RazorpayPaymentData,
)


DOWNTIME_EVENTS = frozenset({
    "payment.downtime.started",
    "payment.downtime.updated",
    "payment.downtime.resolved",
})


SUPPORTED_EVENTS = frozenset({
    "payment.failed",
    "payment.authorized",
    "payment.captured",
    "order.paid",
}) | DOWNTIME_EVENTS


class WebhookPersistenceData(TypedDict):
    """Defines fields accepted by the webhook repository."""

    event_id: str
    account_id: str
    event_type: str
    razorpay_order_id: str | None
    razorpay_payment_id: str | None
    payload: dict[str, Any]
    payload_hash: str
    event_created_at: datetime


def parse_webhook_event(
    raw_body: bytes,
) -> RazorpayWebhookEvent:
    """Parses a validated webhook envelope."""

    try:

        return RazorpayWebhookEvent.model_validate_json(
            raw_body
        )

    except ValidationError:

        raise InvalidWebhookPayloadError(
            "Invalid Razorpay webhook payload."
        ) from None


def extract_entity(
    event: RazorpayWebhookEvent,
    entity_name: str,
) -> dict[str, Any]:
    """Extracts an entity from the webhook payload."""

    try:

        entity = event.payload[entity_name]["entity"]

        if not isinstance(entity, dict):

            raise TypeError("Invalid entity type.")

        return entity

    except (KeyError, TypeError):

        raise InvalidWebhookPayloadError(
            f"Invalid {entity_name} entity in webhook payload."
        ) from None


def sanitize_payment(
    raw_payment: dict[str, Any],
) -> dict[str, Any]:
    """Validates payment data and excludes sensitive fields."""

    try:

        payment = RazorpayPaymentData.model_validate(
            raw_payment
        )

    except ValidationError:

        raise InvalidWebhookPayloadError(
            "Invalid payment entity in webhook payload."
        ) from None

    sanitized = payment.model_dump(
        mode="json",
        exclude={
            "error_description",
        },
    )

    return sanitized


def sanitize_order(
    raw_order: dict[str, Any],
) -> dict[str, Any]:
    """Validates order data and retains permitted fields."""

    try:

        order = RazorpayOrderData.model_validate(
            raw_order
        )

    except ValidationError:

        raise InvalidWebhookPayloadError(
            "Invalid order entity in webhook payload."
        ) from None

    return order.model_dump(
        mode="json",
        exclude={"receipt"},
    )


def sanitize_downtime(
    raw_downtime: dict[str, Any],
) -> dict[str, Any]:
    """Validates and sanitizes a downtime entity."""

    try:

        downtime = WebhookDowntimeEntity.model_validate(
            raw_downtime
        )

    except ValidationError:

        raise InvalidWebhookPayloadError(
            "Invalid downtime entity in webhook payload."
        ) from None

    return downtime.model_dump(
        mode="json"
    )


def map_webhook_event(
    event: RazorpayWebhookEvent,
    event_id: str,
    raw_body: bytes,
) -> WebhookPersistenceData:
    """Converts an authenticated event into database fields."""

    if (
        not event_id
        or len(event_id) > 150
        or len(event.account_id) > 100
        or len(event.event) > 100
    ):

        raise InvalidWebhookPayloadError(
            "Webhook identifiers exceed permitted limits."
        )

    order_id = None
    payment_id = None

    sanitized_payload: dict[str, Any] = {}

    # Process payment events.
    if event.event in {
        "payment.failed",
        "payment.authorized",
        "payment.captured",
    }:

        payment = sanitize_payment(
            extract_entity(event, "payment")
        )

        expected_status = event.event.split(".", 1)[1]

        if payment["status"] != expected_status:

            raise InvalidWebhookPayloadError(
                "Payment status does not match event type."
            )

        payment_id = payment["id"]
        order_id = payment["order_id"]

        sanitized_payload["payment"] = {
            "entity": payment,
        }

    # Process paid order events.
    elif event.event == "order.paid":

        order = sanitize_order(
            extract_entity(event, "order")
        )

        if (
            order["status"] != "paid"
            or order["amount_due"] != 0
            or order["amount_paid"] != order["amount"]
        ):

            raise InvalidWebhookPayloadError(
                "Order paid event contains inconsistent data."
            )

        order_id = order["id"]

        sanitized_payload["order"] = {
            "entity": order,
        }

        if "payment" in event.payload:

            payment = sanitize_payment(
                extract_entity(event, "payment")
            )

            if payment["order_id"] != order_id:

                raise InvalidWebhookPayloadError(
                    "Webhook payment and order do not match."
                )

            if (
                payment["status"] != "captured"
                or not payment["captured"]
            ):

                raise InvalidWebhookPayloadError(
                    "Order paid event contains an "
                    "uncaptured payment."
                )

            payment_id = payment["id"]

            sanitized_payload["payment"] = {
                "entity": payment,
            }

    # Process payment gateway downtime events.
    elif event.event in DOWNTIME_EVENTS:

        downtime = sanitize_downtime(
            extract_entity(
                event,
                "payment.downtime",
            )
        )

        expected_status = event.event.rsplit(".", 1)[1]

        if downtime["status"] != expected_status:

            raise InvalidWebhookPayloadError(
                "Downtime status does not match event type."
            )

        sanitized_payload["payment.downtime"] = {
            "entity": downtime,
        }

    # Convert the webhook timestamp to UTC.
    try:

        event_created_at = datetime.fromtimestamp(
            event.created_at,
            tz=timezone.utc,
        )

    except (ValueError, OverflowError, OSError):

        raise InvalidWebhookPayloadError(
            "Invalid webhook creation timestamp."
        ) from None

    # Return sanitized webhook persistence data.
    return {
        "event_id": event_id,
        "account_id": event.account_id,
        "event_type": event.event,
        "razorpay_order_id": order_id,
        "razorpay_payment_id": payment_id,

        "payload": {
            "entity": "event",
            "account_id": event.account_id,
            "event": event.event,
            "payload": sanitized_payload,
            "created_at": event.created_at,
        },

        "payload_hash": hashlib.sha256(
            raw_body
        ).hexdigest(),

        "event_created_at": event_created_at,
    }