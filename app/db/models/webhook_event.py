"""Defines the database model for received Razorpay webhook events."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class WebhookEvent(Base):
    __tablename__ = "webhook_events"

    __table_args__ = (
        CheckConstraint(
            "processing_status IN "
            "('received', 'processing', 'processed', "
            "'failed', 'ignored')",
            name="valid_processing_status",
        ),
        CheckConstraint(
            "payload_hash ~ '^[0-9a-f]{64}$'",
            name="valid_payload_hash",
        ),
        Index(
            "ix_webhook_events_type_received_at",
            "event_type",
            "received_at",
        ),
        Index(
            "ix_webhook_events_status_received_at",
            "processing_status",
            "received_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    # Unique event identifier supplied by Razorpay
    event_id: Mapped[str] = mapped_column(
        String(150),
        unique=True,
        nullable=False,
    )

    account_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    event_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    # External identifiers allow out-of-order events
    razorpay_order_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        index=True,
    )

    razorpay_payment_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        index=True,
    )

    # Store only the sanitized webhook payload
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
    )

    # SHA-256 hash of the original request body
    payload_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    processing_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        server_default=text("'received'"),
    )

    processing_error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    event_created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )