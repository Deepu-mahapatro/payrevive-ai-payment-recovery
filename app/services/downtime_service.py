"""Process authenticated payment gateway downtime events."""

from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import InvalidWebhookPayloadError
from app.db.models import WebhookEvent, PaymentDowntime
from app.repositories.downtime_repository import DowntimeRepository
from app.schemas.webhook import RazorpayWebhookEvent

from app.services.webhook_mapper import (
    DOWNTIME_EVENTS,
    extract_entity,
    sanitize_downtime,
)


def to_utc_timestamp(value: int) -> datetime:
    """Convert a Unix timestamp to UTC."""

    try:

        return datetime.fromtimestamp(
            value,
            tz=timezone.utc,
        )

    except (ValueError, OverflowError, OSError):

        raise InvalidWebhookPayloadError(
            "Invalid downtime timestamp."
        ) from None


async def process_downtime_event(
    session: AsyncSession,
    event: WebhookEvent,
) -> PaymentDowntime:
    """Persist the latest authenticated downtime state."""

    if event.event_type not in DOWNTIME_EVENTS:

        raise InvalidWebhookPayloadError(
            "Unsupported downtime event."
        )

    envelope = RazorpayWebhookEvent.model_validate(
        event.payload
    )

    downtime = sanitize_downtime(
        extract_entity(
            envelope,
            "payment.downtime",
        )
    )

    expected_status = event.event_type.rsplit(".", 1)[1]

    if (
        envelope.event != event.event_type
        or downtime["status"] != expected_status
    ):

        raise InvalidWebhookPayloadError(
            "Downtime event status mismatch."
        )

    repository = DowntimeRepository(session)

    record = await repository.upsert(
        razorpay_downtime_id=downtime["id"],
        method=downtime["method"],
        status=downtime["status"],
        severity=downtime["severity"],
        scheduled=downtime["scheduled"],
        instrument=downtime["instrument"],
        instrument_schema=downtime["instrument_schema"],
        started_at=to_utc_timestamp(downtime["begin"]),
        ended_at=(
            to_utc_timestamp(downtime["end"])
            if downtime["end"] is not None
            else None
        ),
        razorpay_created_at=to_utc_timestamp(
            downtime["created_at"]
        ),
        razorpay_updated_at=to_utc_timestamp(
            downtime["updated_at"]
        ),
    )

    return record