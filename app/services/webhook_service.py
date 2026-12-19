"""Validates authenticated webhooks and starts durable processing."""

import hashlib
import hmac
import re

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_api_settings

from app.core.exceptions import (
    InvalidWebhookSignatureError,
    MissingWebhookSignatureError,
    MissingWebhookEventIDError,
    ServiceUnavailableError,
    InvalidWebhookPayloadError,
    WebhookAccountMismatchError,
)

from app.schemas.webhook import WebhookResponse

from app.services.webhook_mapper import (
    parse_webhook_event,
    map_webhook_event,
)

from app.services.webhook_processor import (
    process_persisted_webhook,
)


def verify_webhook_signature(
    raw_body: bytes,
    signature: str | None,
) -> None:
    """Verifies the HMAC signature against the exact raw body."""

    settings = get_api_settings()

    secret = (
        settings.razorpay_webhook_secret
        .get_secret_value()
    )

    if not secret:

        raise ServiceUnavailableError(
            "Razorpay webhook secret is not configured."
        )

    if not signature:

        raise MissingWebhookSignatureError()

    if not re.fullmatch(
        r"[A-Fa-f0-9]{64}",
        signature,
    ):

        raise InvalidWebhookSignatureError()

    expected_signature = hmac.new(
        secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(
        expected_signature,
        signature.lower(),
    ):

        raise InvalidWebhookSignatureError()


async def process_webhook_event(
    session: AsyncSession,
    raw_body: bytes,
    event_id: str | None,
) -> WebhookResponse:
    """Validates and persists an authenticated webhook."""

    settings = get_api_settings()

    # Production remains disabled until the reliable
    # background processing and security phases are complete.
    if settings.app_environment not in {
        "development",
        "testing",
    }:

        raise ServiceUnavailableError(
            "Production webhook processing is not enabled."
        )

    if not event_id or not event_id.strip():

        raise MissingWebhookEventIDError()

    if not re.fullmatch(
        r"[A-Za-z0-9_-]{1,150}",
        event_id,
    ):

        raise InvalidWebhookPayloadError(
            "Invalid webhook event identifier."
        )

    event = parse_webhook_event(
        raw_body
    )

    configured_account = (
        settings.razorpay_account_id.strip()
    )

    if not configured_account:

        raise ServiceUnavailableError(
            "Razorpay webhook account is not configured."
        )

    if event.account_id != configured_account:

        raise WebhookAccountMismatchError()

    event_data = map_webhook_event(
        event,
        event_id,
        raw_body,
    )

    return await process_persisted_webhook(
        session,
        event_data,
    )