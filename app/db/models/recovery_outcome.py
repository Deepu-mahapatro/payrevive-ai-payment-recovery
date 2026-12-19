"""Store protected recovery outcomes and payment observations."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)

from sqlalchemy.dialects.postgresql import (
    JSONB,
    UUID as PG_UUID,
)

from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RecoveryOutcome(Base):

    __tablename__ = "recovery_outcomes"

    __table_args__ = (

        UniqueConstraint(
            "execution_id",
            name="uq_recovery_outcomes_execution",
        ),

        UniqueConstraint(
            "decision_id",
            name="uq_recovery_outcomes_decision",
        ),

        UniqueConstraint(
            "payment_id",
            name="uq_recovery_outcomes_payment",
        ),

        CheckConstraint(
            "outcome_source = 'DATABASE'",
            name="ck_recovery_outcomes_source",
        ),

        CheckConstraint(
            "outcome_status IN ('BLOCKED', 'STOPPED')",
            name="ck_recovery_outcomes_status",
        ),

        CheckConstraint(
            "feedback_status = 'NOT_ELIGIBLE'",
            name="ck_recovery_outcomes_feedback",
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
            name="ck_recovery_outcomes_selected_action",
        ),

        CheckConstraint(
            """
            effective_action IN (
                'MANUAL_REVIEW',
                'STOP_RETRY'
            )
            """,
            name="ck_recovery_outcomes_effective_action",
        ),

        CheckConstraint(
            """
            outstanding_amount_paise IS NULL
            OR outstanding_amount_paise >= 0
            """,
            name="ck_recovery_outcomes_amount",
        ),

        CheckConstraint(
            "recovered_amount_paise = 0",
            name="ck_recovery_outcomes_recovered",
        ),

        CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="ck_recovery_outcomes_currency",
        ),

        CheckConstraint(
            "reward IS NULL",
            name="ck_recovery_outcomes_reward",
        ),

        CheckConstraint(
            """
            CASE
                WHEN jsonb_typeof(reasons) = 'array'
                THEN jsonb_array_length(reasons) > 0
                ELSE false
            END
            """,
            name="ck_recovery_outcomes_reasons",
        ),

        CheckConstraint(
            """
            jsonb_typeof(observation) = 'object'
            AND observation ?& ARRAY[
                'payment_id',
                'order_id',
                'payment_status',
                'order_status',
                'payment_amount_paise',
                'order_amount_due_paise',
                'currency',
                'observed_at'
            ]
            """,
            name="ck_recovery_outcomes_observation",
        ),

        CheckConstraint(
            """
            (observation ->> 'currency')
                IS NOT DISTINCT FROM currency
            AND
            (observation ->> 'order_amount_due_paise')
                IS NOT DISTINCT FROM
                outstanding_amount_paise::text
            """,
            name="ck_recovery_outcomes_observation_values",
        ),

        CheckConstraint(
            """
            simulation_only
            AND NOT outcome_verified
            AND NOT attribution_verified
            AND NOT execution_authorized
            AND NOT execution_performed
            AND NOT learning_allowed
            AND NOT feedback_expected
            AND NOT posterior_updated
            """,
            name="ck_recovery_outcomes_safety",
        ),

        CheckConstraint(
            "learning_mode = 'DISABLED'",
            name="ck_recovery_outcomes_learning_mode",
        ),

        CheckConstraint(
            "deployment_status = 'NOT_APPROVED'",
            name="ck_recovery_outcomes_deployment",
        ),

        Index(
            "ix_recovery_outcomes_status_observed",
            "outcome_status",
            "observed_at",
        ),

        Index(
            "ix_recovery_outcomes_created_at",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
    )

    execution_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "recovery_executions.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    decision_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "recovery_decisions.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    payment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "payments.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    outcome_source: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        server_default=text("'DATABASE'"),
    )

    outcome_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    feedback_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        server_default=text("'NOT_ELIGIBLE'"),
    )

    selected_action: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    effective_action: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    outstanding_amount_paise: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    recovered_amount_paise: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        server_default=text("0"),
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
    )

    reward: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    observation: Mapped[dict] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
    )

    reasons: Mapped[list] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
    )

    outcome_verified: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=false(),
    )

    attribution_verified: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=false(),
    )

    simulation_only: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=true(),
    )

    execution_authorized: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=false(),
    )

    execution_performed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=false(),
    )

    learning_allowed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=false(),
    )

    feedback_expected: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=false(),
    )

    posterior_updated: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=false(),
    )

    learning_mode: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        server_default=text("'DISABLED'"),
    )

    deployment_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        server_default=text("'NOT_APPROVED'"),
    )

    observed_at: Mapped[datetime] = mapped_column(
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