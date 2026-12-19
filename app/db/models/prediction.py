"""Store payment failure diagnosis and ML prediction results."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Prediction(Base):
    __tablename__ = "predictions"

    __table_args__ = (
        UniqueConstraint(
            "payment_id",
            name="uq_predictions_payment_id",
        ),
        CheckConstraint(
            "diagnosis_status IN "
            "('BLOCKED', 'ACCEPTED', 'UNCERTAIN', "
            "'INVALID_INPUT', 'INFERENCE_FAILED', "
            "'REQUIRES_VERIFICATION')",
            name="valid_diagnosis_status",
        ),
        CheckConstraint(
            "confidence_level IS NULL OR "
            "confidence_level IN ('HIGH', 'MEDIUM', 'LOW')",
            name="valid_confidence_level",
        ),
        CheckConstraint(
            "confidence IS NULL OR "
            "confidence BETWEEN 0 AND 1",
            name="valid_confidence",
        ),
        CheckConstraint(
            "normalized_entropy IS NULL OR "
            "normalized_entropy BETWEEN 0 AND 1",
            name="valid_normalized_entropy",
        ),
        CheckConstraint(
            "probability_margin IS NULL OR "
            "probability_margin BETWEEN 0 AND 1",
            name="valid_probability_margin",
        ),
        CheckConstraint(
            "latency_ms >= 0 "
            "AND latency_ms < 'Infinity'::double precision",
            name="valid_latency",
        ),
        CheckConstraint(
            "automatic_payment_retry_allowed = false",
            name="automatic_retry_disabled",
        ),
        CheckConstraint(
            "recovery_blocked = true",
            name="recovery_execution_blocked",
        ),
        CheckConstraint(
            "manual_review_required = true",
            name="manual_review_required",
        ),
        CheckConstraint(
            """
            (
                diagnosis_status IN (
                    'ACCEPTED',
                    'UNCERTAIN',
                    'REQUIRES_VERIFICATION'
                )
                AND predicted_cause IS NOT NULL
                AND confidence IS NOT NULL
                AND confidence_level IS NOT NULL
                AND class_probabilities IS NOT NULL
                AND explanation IS NOT NULL
                AND model_version IS NOT NULL
                AND calibration_version IS NOT NULL
                AND calibration_method IS NOT NULL
                AND normalized_entropy IS NOT NULL
                AND probability_margin IS NOT NULL
            )
            OR
            (
                diagnosis_status IN (
                    'BLOCKED',
                    'INVALID_INPUT',
                    'INFERENCE_FAILED'
                )
                AND predicted_cause IS NULL
                AND confidence IS NULL
                AND class_probabilities IS NULL
                AND explanation IS NULL
                AND normalized_entropy IS NULL
                AND probability_margin IS NULL
            )
            """,
            name="diagnosis_result_consistency",
        ),
        Index(
            "ix_predictions_status_created_at",
            "diagnosis_status",
            "created_at",
        ),
        Index(
            "ix_predictions_created_at",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    payment_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "payments.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    predicted_cause: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    confidence: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    confidence_level: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
    )

    class_probabilities: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    normalized_entropy: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    probability_margin: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    explanation: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    input_features: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
    )

    model_version: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    calibration_version: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    calibration_method: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    diagnosis_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    compatibility: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    block_reasons: Mapped[list] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
    )

    diagnosis_payload: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    recovery_blocked: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("true"),
    )

    automatic_payment_retry_allowed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("false"),
    )

    manual_review_required: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("true"),
    )

    latency_ms: Mapped[float] = mapped_column(
        Float,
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