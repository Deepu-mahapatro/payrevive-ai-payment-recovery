"""Store payment gateway downtime records in PostgreSQL."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PaymentDowntime(Base):
    __tablename__ = "payment_downtime_events"

    __table_args__ = (
        CheckConstraint(
            "status IN ('started', 'updated', 'resolved')",
            name="downtime_valid_status",
        ),
        CheckConstraint(
            "ended_at IS NULL OR ended_at >= started_at",
            name="downtime_valid_period",
        ),
        Index(
            "ix_downtime_method_status",
            "method",
            "status",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    razorpay_downtime_id: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
    )

    method: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    severity: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    scheduled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )

    instrument: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
    )

    instrument_schema: Mapped[list] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
    )

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    razorpay_created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    razorpay_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )