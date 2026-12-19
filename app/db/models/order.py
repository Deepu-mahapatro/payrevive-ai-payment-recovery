"""Defines the database model for Razorpay orders."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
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
    from app.db.models.payment import Payment


class Order(Base):
    __tablename__ = "orders"

    __table_args__ = (
        CheckConstraint(
            "amount > 0",
            name="positive_amount",
        ),
        CheckConstraint(
            "amount_paid >= 0",
            name="non_negative_amount_paid",
        ),
        CheckConstraint(
            "amount_due >= 0",
            name="non_negative_amount_due",
        ),
        CheckConstraint(
            "attempts >= 0",
            name="non_negative_attempts",
        ),
        Index(
            "ix_orders_status_created_at",
            "status",
            "created_at",
        ),
    )

    # Internal database identifier
    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    # External Razorpay identifier
    razorpay_order_id: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
    )

    receipt: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    # Monetary amounts are stored in paise
    amount: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    amount_paid: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        server_default=text("0"),
    )

    amount_due: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("0"),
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

    # One order can have multiple payments
    payments: Mapped[list[Payment]] = relationship(
        back_populates="order",
        lazy="raise",
        passive_deletes="all",
    )