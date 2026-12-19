"""Defines the database model for Razorpay payment attempts."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
    relationship,
)

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.order import Order


class Payment(Base):
    __tablename__ = "payments"

    __table_args__ = (
        CheckConstraint(
            "amount > 0",
            name="positive_amount",
        ),
        Index(
            "ix_payments_status_created_at",
            "status",
            "created_at",
        ),
        Index(
            "ix_payments_method_created_at",
            "method",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    # Links the payment to an internal order
    order_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "orders.id",
            ondelete="RESTRICT",
        ),
        nullable=True,
        index=True,
    )

    razorpay_payment_id: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
    )

    amount: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
    )

    method: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    captured: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("false"),
    )

    # Payment method information
    bank: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    card_network: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
    )

    card_type: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
    )

    card_issuer: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    international: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
    )

    # Failure information used for payment diagnosis
    error_code: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    error_description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    error_source: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    error_step: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    error_reason: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    razorpay_created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    # Multiple payments can belong to one order
    order: Mapped[Order | None] = relationship(
        back_populates="payments",
        lazy="raise",
    )