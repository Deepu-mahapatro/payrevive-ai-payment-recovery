"""Store protected reward evaluations."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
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


class RecoveryFeedback(Base):

    __tablename__ = "recovery_feedback"

    __table_args__ = (

        UniqueConstraint(
            "outcome_id",
            name="uq_recovery_feedback_outcome",
        ),

        CheckConstraint(
            "feedback_status = 'NOT_ELIGIBLE'",
            name="ck_recovery_feedback_status",
        ),

        CheckConstraint(
            "reward IS NULL",
            name="ck_recovery_feedback_reward",
        ),

        CheckConstraint(
            "alpha_increment = 0",
            name="ck_recovery_feedback_alpha",
        ),

        CheckConstraint(
            "beta_increment = 0",
            name="ck_recovery_feedback_beta",
        ),

        CheckConstraint(
            "recovered_amount_paise = 0",
            name="ck_recovery_feedback_recovered",
        ),

        CheckConstraint(
            """
            simulation_only
            AND NOT reward_assigned
            AND NOT reward_eligible
            AND NOT outcome_verified
            AND NOT attribution_verified
            AND NOT execution_authorized
            AND NOT execution_performed
            AND NOT learning_allowed
            AND NOT feedback_expected
            AND NOT posterior_updated
            """,
            name="ck_recovery_feedback_safety",
        ),

        CheckConstraint(
            "learning_mode = 'DISABLED'",
            name="ck_recovery_feedback_learning_mode",
        ),

        CheckConstraint(
            "deployment_status = 'NOT_APPROVED'",
            name="ck_recovery_feedback_deployment",
        ),

        CheckConstraint(
            "schema_version = '1.0.0'",
            name="ck_recovery_feedback_schema_version",
        ),

        CheckConstraint(
            """
            CASE
                WHEN jsonb_typeof(reasons) = 'array'
                THEN jsonb_array_length(reasons) > 0
                ELSE false
            END
            """,
            name="ck_recovery_feedback_reasons",
        ),

        Index(
            "ix_recovery_feedback_status_calculated",
            "feedback_status",
            "calculated_at",
        ),

        Index(
            "ix_recovery_feedback_created_at",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
    )

    outcome_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "recovery_outcomes.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    feedback_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        server_default=text("'NOT_ELIGIBLE'"),
    )

    reward: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    reward_assigned: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=false(),
    )

    reward_eligible: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=false(),
    )

    alpha_increment: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("0"),
    )

    beta_increment: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("0"),
    )

    recovered_amount_paise: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        server_default=text("0"),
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

    schema_version: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=text("'1.0.0'"),
    )

    reasons: Mapped[list] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
    )

    calculated_at: Mapped[datetime] = mapped_column(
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