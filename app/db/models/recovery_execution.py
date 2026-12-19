"""Store protected recovery execution results."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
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

from sqlalchemy.orm import (
    Mapped,
    mapped_column,
    relationship,
)

from app.db.base import Base


class RecoveryExecution(Base):

    __tablename__ = "recovery_executions"

    __table_args__ = (

        UniqueConstraint(
            "decision_id",
            name="uq_recovery_executions_decision_id",
        ),

        UniqueConstraint(
            "payment_id",
            name="uq_recovery_executions_payment_id",
        ),

        CheckConstraint(
            "execution_source = 'DATABASE'",
            name="ck_recovery_executions_source",
        ),

        CheckConstraint(
            "execution_status IN ('BLOCKED', 'STOPPED')",
            name="ck_recovery_executions_status",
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
            name="ck_recovery_executions_selected_action",
        ),

        CheckConstraint(
            """
            effective_action IN (
                'MANUAL_REVIEW',
                'STOP_RETRY'
            )
            """,
            name="ck_recovery_executions_effective_action",
        ),

        CheckConstraint(
            """
            outstanding_amount_paise IS NULL
            OR outstanding_amount_paise >= 0
            """,
            name="ck_recovery_executions_amount",
        ),

        CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="ck_recovery_executions_currency",
        ),

        CheckConstraint(
            "length(trim(operation)) > 0",
            name="ck_recovery_executions_operation",
        ),

        CheckConstraint(
            "minimum_delay_minutes = 0",
            name="ck_recovery_executions_delay",
        ),

        CheckConstraint(
            "earliest_execution_at IS NULL",
            name="ck_recovery_executions_schedule",
        ),

        CheckConstraint(
            """
            jsonb_typeof(eligibility) = 'object'
            AND eligibility ? 'decision_id'
            AND eligibility ? 'payment_id'
            AND eligibility ? 'effective_action'
            AND eligibility ? 'eligibility_status'
            AND eligibility ? 'block_reasons'
            """,
            name="ck_recovery_executions_eligibility",
        ),

        CheckConstraint(
            """
            (eligibility ->> 'decision_id')
                IS NOT DISTINCT FROM decision_id::text
            AND
            (eligibility ->> 'effective_action')
                IS NOT DISTINCT FROM effective_action
            AND
            (eligibility ->> 'selected_action')
                IS NOT DISTINCT FROM selected_action
            """,
            name="ck_recovery_executions_identity",
        ),

        CheckConstraint(
            """
            CASE
                WHEN jsonb_typeof(block_reasons) = 'array'
                THEN jsonb_array_length(block_reasons) > 0
                ELSE FALSE
            END
            """,
            name="ck_recovery_executions_block_reasons",
        ),

        CheckConstraint(
            "payment_link IS NULL",
            name="ck_recovery_executions_payment_link",
        ),

        CheckConstraint(
            "length(trim(message)) > 0",
            name="ck_recovery_executions_message",
        ),

        CheckConstraint(
            "execution_mode = 'SIMULATION_ONLY'",
            name="ck_recovery_executions_mode",
        ),

        CheckConstraint(
            """
            simulation_only IS TRUE
            AND recovery_blocked IS TRUE
            AND execution_authorized IS FALSE
            AND execution_performed IS FALSE
            AND gateway_called IS FALSE
            AND customer_contacted IS FALSE
            AND payment_link_created IS FALSE
            AND automatic_payment_retry_allowed IS FALSE
            AND manual_review_required IS TRUE
            AND learning_allowed IS FALSE
            AND feedback_expected IS FALSE
            """,
            name="ck_recovery_executions_safety",
        ),

        CheckConstraint(
            """
            (eligibility -> 'simulation_only')
                IS NOT DISTINCT FROM 'true'::jsonb
            AND
            (eligibility -> 'recovery_blocked')
                IS NOT DISTINCT FROM 'true'::jsonb
            AND
            (eligibility -> 'execution_authorized')
                IS NOT DISTINCT FROM 'false'::jsonb
            AND
            (eligibility -> 'external_execution_allowed')
                IS NOT DISTINCT FROM 'false'::jsonb
            AND
            (eligibility -> 'gateway_operation_allowed')
                IS NOT DISTINCT FROM 'false'::jsonb
            AND
            (eligibility -> 'customer_contact_allowed')
                IS NOT DISTINCT FROM 'false'::jsonb
            AND
            (eligibility -> 'automatic_payment_retry_allowed')
                IS NOT DISTINCT FROM 'false'::jsonb
            AND
            (eligibility -> 'manual_review_required')
                IS NOT DISTINCT FROM 'true'::jsonb
            AND
            (eligibility -> 'learning_allowed')
                IS NOT DISTINCT FROM 'false'::jsonb
            AND
            (eligibility -> 'feedback_expected')
                IS NOT DISTINCT FROM 'false'::jsonb
            AND
            (eligibility ->> 'deployment_status')
                IS NOT DISTINCT FROM 'NOT_APPROVED'
            """,
            name="ck_recovery_executions_eligibility_safety",
        ),

        CheckConstraint(
            "deployment_status = 'NOT_APPROVED'",
            name="ck_recovery_executions_deployment",
        ),

        CheckConstraint(
            """
            latency_ms >= 0
            AND latency_ms < 'Infinity'::double precision
            """,
            name="ck_recovery_executions_latency",
        ),

        CheckConstraint(
            "updated_at >= created_at",
            name="ck_recovery_executions_timestamps",
        ),

        CheckConstraint(
            """
            (
                execution_status = 'STOPPED'
                AND effective_action = 'STOP_RETRY'
                AND operation = 'TERMINATE_RECOVERY'
                AND
                (eligibility ->> 'eligibility_status')
                    IS NOT DISTINCT FROM 'TERMINAL'
            )
            OR
            (
                execution_status = 'BLOCKED'
                AND effective_action = 'MANUAL_REVIEW'
                AND
                (eligibility ->> 'eligibility_status')
                    IS NOT DISTINCT FROM 'BLOCKED'
            )
            """,
            name="ck_recovery_executions_consistency",
        ),

        Index(
            "ix_recovery_executions_created_at",
            "created_at",
        ),

        Index(
            "ix_recovery_executions_status_created_at",
            "execution_status",
            "created_at",
        ),

        Index(
            "ix_recovery_executions_action_created_at",
            "effective_action",
            "created_at",
        ),

    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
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

    plan_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=True,
    )

    execution_source: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="DATABASE",
        server_default=text("'DATABASE'"),
    )

    execution_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    selected_action: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    effective_action: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    outstanding_amount_paise: Mapped[int | None] = (
        mapped_column(
            BigInteger,
            nullable=True,
        )
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
    )

    operation: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    minimum_delay_minutes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    earliest_execution_at: Mapped[datetime | None] = (
        mapped_column(
            DateTime(timezone=True),
            nullable=True,
        )
    )

    eligibility: Mapped[dict] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
    )

    payment_link: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    block_reasons: Mapped[list] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
    )

    message: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    execution_mode: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="SIMULATION_ONLY",
        server_default=text("'SIMULATION_ONLY'"),
    )

    simulation_only: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=true(),
    )

    recovery_blocked: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=true(),
    )

    execution_authorized: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )

    execution_performed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )

    gateway_called: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )

    customer_contacted: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )

    payment_link_created: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )

    automatic_payment_retry_allowed: Mapped[bool] = (
        mapped_column(
            Boolean,
            nullable=False,
            default=False,
            server_default=false(),
        )
    )

    manual_review_required: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=true(),
    )

    learning_allowed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )

    feedback_expected: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )

    deployment_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="NOT_APPROVED",
        server_default=text("'NOT_APPROVED'"),
    )

    latency_ms: Mapped[float] = mapped_column(
        Double,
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

    decision: Mapped["RecoveryDecision"] = relationship(
        "RecoveryDecision",
        lazy="raise",
    )

    payment: Mapped["Payment"] = relationship(
        "Payment",
        lazy="raise",
    )