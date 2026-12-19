"""Stores protected payment recovery decisions."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)

from sqlalchemy.dialects.postgresql import (
    JSONB,
    UUID as PGUUID,
)

from sqlalchemy.orm import (
    Mapped,
    mapped_column,
    relationship,
)

from app.db.base import Base


class RecoveryDecision(Base):

    __tablename__ = "recovery_decisions"

    __table_args__ = (

        UniqueConstraint(
            "payment_id",
            name="uq_recovery_decisions_payment_id",
        ),

        CheckConstraint(
            "decision_source = 'DATABASE'",
            name="decision_source",
        ),

        CheckConstraint(
            """
            decision_status IN (
                'RECOVERY_RECOMMENDED',
                'MANUAL_REVIEW_REQUIRED',
                'STOP_RETRY',
                'DECISION_FAILED'
            )
            """,
            name="decision_status",
        ),

        CheckConstraint(
            """
            eligibility_status IN (
                'ELIGIBLE',
                'BLOCKED',
                'TERMINAL'
            )
            """,
            name="eligibility_status",
        ),

        CheckConstraint(
            """
            selected_action IN (
                'IMMEDIATE_RETRY',
                'DELAYED_RETRY',
                'REQUEST_REAUTHENTICATION',
                'REQUEST_CORRECTION',
                'NOTIFY_CUSTOMER',
                'ESCALATE_MERCHANT',
                'MANUAL_REVIEW',
                'STOP_RETRY'
            )
            """,
            name="selected_action",
        ),

        CheckConstraint(
            "payment_amount_paise > 0",
            name="positive_payment_amount",
        ),

        CheckConstraint(
            """
            outstanding_amount_paise IS NULL
            OR outstanding_amount_paise >= 0
            """,
            name="nonnegative_outstanding_amount",
        ),

        CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="currency_format",
        ),

        CheckConstraint(
            """
            diagnosis_confidence IS NULL
            OR diagnosis_confidence BETWEEN 0 AND 1
            """,
            name="diagnosis_confidence_range",
        ),

        CheckConstraint(
            """
            sampled_probability IS NULL
            OR sampled_probability BETWEEN 0 AND 1
            """,
            name="sampled_probability_range",
        ),

        CheckConstraint(
            """
            posterior_mean IS NULL
            OR posterior_mean BETWEEN 0 AND 1
            """,
            name="posterior_mean_range",
        ),

        CheckConstraint(
            """
            minimum_delay_minutes IS NULL
            OR minimum_delay_minutes >= 0
            """,
            name="minimum_delay_nonnegative",
        ),

        CheckConstraint(
            """
            latency_ms >= 0
            AND latency_ms < 'Infinity'::double precision
            """,
            name="finite_latency",
        ),

        CheckConstraint(
            """
            jsonb_typeof(eligible_actions) = 'array'
            AND eligible_actions ? selected_action
            """,
            name="eligible_actions_valid",
        ),

        CheckConstraint(
            "jsonb_typeof(excluded_actions) = 'object'",
            name="excluded_actions_valid",
        ),

        CheckConstraint(
            "jsonb_typeof(action_scores) = 'array'",
            name="action_scores_valid",
        ),

        CheckConstraint(
            """
            context IS NULL
            OR jsonb_typeof(context) = 'object'
            """,
            name="context_valid",
        ),

        CheckConstraint(
            """
            jsonb_typeof(explanation) = 'object'
            AND explanation ? 'summary'
            AND explanation ? 'selection_reason'
            AND explanation ? 'block_reasons'
            """,
            name="explanation_valid",
        ),

        CheckConstraint(
            """
            simulation_only IS TRUE
            AND recovery_blocked IS TRUE
            AND execution_authorized IS FALSE
            AND automatic_payment_retry_allowed IS FALSE
            AND manual_review_required IS TRUE
            AND learning_allowed IS FALSE
            AND feedback_expected IS FALSE
            AND deployment_status = 'NOT_APPROVED'
            """,
            name="execution_safety",
        ),

        CheckConstraint(
            """
            (
                decision_status = 'RECOVERY_RECOMMENDED'
                AND eligibility_status = 'ELIGIBLE'
                AND selected_action NOT IN (
                    'MANUAL_REVIEW',
                    'STOP_RETRY'
                )
                AND prediction_id IS NOT NULL
                AND policy_version IS NOT NULL
                AND model_version IS NOT NULL
                AND predicted_cause IS NOT NULL
                AND diagnosis_status IS NOT NULL
                AND diagnosis_status = 'ACCEPTED'
                AND diagnosis_confidence IS NOT NULL
                AND context IS NOT NULL
                AND context_key IS NOT NULL
                AND sampled_probability IS NOT NULL
                AND posterior_mean IS NOT NULL
                AND action_scores <> '[]'::jsonb
            )
            OR
            (
                decision_status <> 'RECOVERY_RECOMMENDED'
                AND context IS NULL
                AND context_key IS NULL
                AND sampled_probability IS NULL
                AND posterior_mean IS NULL
                AND action_scores = '[]'::jsonb
                AND
                (
                    (
                        decision_status = 'STOP_RETRY'
                        AND eligibility_status = 'TERMINAL'
                        AND selected_action = 'STOP_RETRY'
                        AND eligible_actions =
                            '["STOP_RETRY"]'::jsonb
                    )
                    OR
                    (
                        decision_status IN (
                            'MANUAL_REVIEW_REQUIRED',
                            'DECISION_FAILED'
                        )
                        AND eligibility_status = 'BLOCKED'
                        AND selected_action = 'MANUAL_REVIEW'
                        AND eligible_actions =
                            '["MANUAL_REVIEW"]'::jsonb
                    )
                )
            )
            """,
            name="decision_consistency",
        ),

        Index(
            "ix_recovery_decisions_prediction_id",
            "prediction_id",
        ),

        Index(
            "ix_recovery_decisions_created_at",
            "created_at",
        ),

        Index(
            "ix_recovery_decisions_status_created_at",
            "decision_status",
            "created_at",
        ),

        Index(
            "ix_recovery_decisions_action_created_at",
            "selected_action",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    payment_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey(
            "payments.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    prediction_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey(
            "predictions.id",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    decision_source: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    decision_status: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
    )

    eligibility_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    selected_action: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    selection_method: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    eligible_actions: Mapped[list[str]] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
    )

    excluded_actions: Mapped[
        dict[str, list[str]]
    ] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )

    policy_version: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    model_version: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    predicted_cause: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    diagnosis_status: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
    )

    diagnosis_confidence: Mapped[
        float | None
    ] = mapped_column(
        Float,
        nullable=True,
    )

    payment_amount_paise: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    outstanding_amount_paise: Mapped[
        int | None
    ] = mapped_column(
        BigInteger,
        nullable=True,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
    )

    context: Mapped[
        dict[str, str] | None
    ] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    context_key: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    sampled_probability: Mapped[
        float | None
    ] = mapped_column(
        Float,
        nullable=True,
    )

    posterior_mean: Mapped[
        float | None
    ] = mapped_column(
        Float,
        nullable=True,
    )

    action_scores: Mapped[
        list[dict[str, Any]]
    ] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )

    minimum_delay_minutes: Mapped[
        int | None
    ] = mapped_column(
        Integer,
        nullable=True,
    )

    explanation: Mapped[
        dict[str, Any]
    ] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
    )

    learning_allowed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )

    feedback_expected: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )

    simulation_only: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )

    recovery_blocked: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )

    execution_authorized: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )

    automatic_payment_retry_allowed: Mapped[
        bool
    ] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )

    manual_review_required: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )

    deployment_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="NOT_APPROVED",
        server_default=text("'NOT_APPROVED'"),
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

    payment: Mapped["Payment"] = relationship(
        "Payment",
        lazy="raise",
    )

    prediction: Mapped["Prediction | None"] = relationship(
        "Prediction",
        lazy="raise",
    )