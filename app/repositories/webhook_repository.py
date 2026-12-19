"""Handles database persistence and deduplication of webhook events."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import WebhookEvent
from app.core.exceptions import WebhookEventConflictError


class WebhookRepository:

    VALID_STATUSES = frozenset({
        "received",
        "processing",
        "processed",
        "failed",
        "ignored",
    })

    TERMINAL_STATUSES = frozenset({
        "processed",
        "failed",
        "ignored",
    })

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        event_id: str,
        account_id: str,
        event_type: str,
        payload: dict[str, Any],
        payload_hash: str,
        event_created_at: datetime,
        razorpay_order_id: str | None = None,
        razorpay_payment_id: str | None = None,
    ) -> WebhookEvent:
        """Creates a new webhook event."""

        event = WebhookEvent(
            event_id=event_id,
            account_id=account_id,
            event_type=event_type,
            payload=payload,
            payload_hash=payload_hash,
            event_created_at=event_created_at,
            razorpay_order_id=razorpay_order_id,
            razorpay_payment_id=razorpay_payment_id,
            processing_status="received",
        )

        self.session.add(event)

        await self.session.flush()
        await self.session.refresh(event)

        return event

    async def get_by_event_id(
        self,
        event_id: str,
    ) -> WebhookEvent | None:
        """Retrieves a webhook using its external event ID."""

        statement = select(WebhookEvent).where(
            WebhookEvent.event_id == event_id
        )

        result = await self.session.execute(
            statement,
            execution_options={
                "populate_existing": True,
            },
        )

        return result.scalar_one_or_none()

    async def exists(
        self,
        event_id: str,
    ) -> bool:
        """Checks whether a webhook event exists."""

        statement = select(
            exists().where(
                WebhookEvent.event_id == event_id
            )
        )

        result = await self.session.execute(statement)

        return result.scalar_one()

    async def insert_if_absent(
        self,
        *,
        event_id: str,
        account_id: str,
        event_type: str,
        payload: dict[str, Any],
        payload_hash: str,
        event_created_at: datetime,
        razorpay_order_id: str | None = None,
        razorpay_payment_id: str | None = None,
    ) -> tuple[WebhookEvent, bool]:
        """Atomically inserts an event unless it already exists."""

        statement = insert(WebhookEvent).values(
            event_id=event_id,
            account_id=account_id,
            event_type=event_type,
            payload=payload,
            payload_hash=payload_hash,
            event_created_at=event_created_at,
            razorpay_order_id=razorpay_order_id,
            razorpay_payment_id=razorpay_payment_id,
            processing_status="received",
        )

        statement = (
            statement
            .on_conflict_do_nothing(
                index_elements=[WebhookEvent.event_id]
            )
            .returning(WebhookEvent)
        )

        result = await self.session.execute(statement)

        inserted_event = result.scalar_one_or_none()

        if inserted_event is not None:
            return inserted_event, True

        # An existing event prevented the insertion.
        existing_event = await self.get_by_event_id(
            event_id
        )

        if existing_event is None:
            raise RuntimeError(
                "Existing webhook event could not be retrieved."
            )

        # Reject reuse of an event ID with different content.
        if (
            existing_event.payload_hash != payload_hash
            or existing_event.account_id != account_id
            or existing_event.event_type != event_type
        ):
            raise WebhookEventConflictError(
                "Webhook event ID already exists with different content."
            )

        return existing_event, False

    async def update_processing_status(
        self,
        event_id: str,
        *,
        status: str,
        processing_error: str | None = None,
    ) -> WebhookEvent | None:
        """Updates the webhook processing lifecycle."""

        if status not in self.VALID_STATUSES:
            raise ValueError(
                "Invalid webhook processing status."
            )

        if status != "failed" and processing_error is not None:
            raise ValueError(
                "Processing errors are allowed only for failed events."
            )

        processed_at = (
            func.now()
            if status in self.TERMINAL_STATUSES
            else None
        )

        statement = (
            update(WebhookEvent)
            .where(
                WebhookEvent.event_id == event_id
            )
            .values(
                processing_status=status,
                processing_error=processing_error,
                processed_at=processed_at,
            )
            .returning(WebhookEvent)
        )

        result = await self.session.execute(
            statement,
            execution_options={
                "populate_existing": True,
            },
        )

        return result.scalar_one_or_none()
    
    async def get_by_event_id_for_update(
        self,
        event_id: str,
    ) -> WebhookEvent | None:
        """Locks an event row for exclusive processing."""

        statement = (
            select(WebhookEvent)
            .where(
                WebhookEvent.event_id == event_id
            )
            .with_for_update()
            .execution_options(
                populate_existing=True
            )
        )

        result = await self.session.execute(
            statement
        )

        return result.scalar_one_or_none()