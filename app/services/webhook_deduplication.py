"""Provides persistent PostgreSQL webhook deduplication."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import WebhookEvent

from app.repositories import WebhookRepository

from app.services.webhook_mapper import (
    WebhookPersistenceData,
)


TERMINAL_EVENT_STATUSES = frozenset({
    "processed",
    "ignored",
})


async def register_webhook_event(
    session: AsyncSession,
    event_data: WebhookPersistenceData,
) -> tuple[WebhookEvent, bool]:
    """Stores a new event or retrieves an existing event."""

    repository = WebhookRepository(session)

    return await repository.insert_if_absent(
        **event_data
    )


async def lock_webhook_event(
    session: AsyncSession,
    event_id: str,
) -> WebhookEvent:
    """Obtains an exclusive database lock on an event."""

    repository = WebhookRepository(session)

    event = await repository.get_by_event_id_for_update(
        event_id
    )

    if event is None:

        raise RuntimeError(
            "Registered webhook event could not be retrieved."
        )

    return event


def is_terminal_event(
    event: WebhookEvent,
) -> bool:
    """Checks whether processing is already complete."""

    return (
        event.processing_status
        in TERMINAL_EVENT_STATUSES
    )