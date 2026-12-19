"""Define protected recovery reward contracts."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from app.schemas.recovery_outcome import (
    FeedbackStatus,
    LearningMode,
    OutcomeReason,
    OutcomeSource,
    RecoveryOutcomeStatus,
)


class RecoveryRewardResult(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        hide_input_in_errors=True,
    )

    reward_id: UUID

    outcome_id: UUID

    execution_id: UUID

    decision_id: UUID

    payment_id: str = Field(
        pattern=r"^pay_[A-Za-z0-9_-]{1,96}$",
        max_length=100,
    )

    selected_action: str = Field(
        min_length=1,
        max_length=100,
    )

    effective_action: str = Field(
        min_length=1,
        max_length=100,
    )

    outcome_source: OutcomeSource

    outcome_status: RecoveryOutcomeStatus

    reward: None = None

    reward_assigned: Literal[False] = False

    reward_eligible: Literal[False] = False

    alpha_increment: Literal[0] = 0

    beta_increment: Literal[0] = 0

    recovered_amount_paise: Literal[0] = 0

    feedback_status: Literal[
        FeedbackStatus.NOT_ELIGIBLE
    ] = FeedbackStatus.NOT_ELIGIBLE

    learning_mode: Literal[
        LearningMode.DISABLED
    ] = LearningMode.DISABLED

    simulation_only: Literal[True] = True

    outcome_verified: Literal[False] = False

    attribution_verified: Literal[False] = False

    execution_authorized: Literal[False] = False

    execution_performed: Literal[False] = False

    learning_allowed: Literal[False] = False

    feedback_expected: Literal[False] = False

    posterior_updated: Literal[False] = False

    deployment_status: Literal[
        "NOT_APPROVED"
    ] = "NOT_APPROVED"

    reasons: tuple[OutcomeReason, ...] = Field(
        min_length=1,
    )

    calculated_at: datetime

    @model_validator(mode="after")
    def validate_reward_safety(self):

        if self.calculated_at.utcoffset() is None:

            raise ValueError(
                "Reward timestamp must be timezone-aware."
            )

        if self.outcome_status in (
            RecoveryOutcomeStatus.SUCCESS,
            RecoveryOutcomeStatus.FAILED,
        ):

            raise ValueError(
                "Authorized recovery outcomes are unavailable."
            )

        if (
            self.outcome_source
            == OutcomeSource.CONTROLLED_SIMULATION
            and self.outcome_status
            != RecoveryOutcomeStatus.SIMULATED
        ):

            raise ValueError(
                "Controlled outcomes must remain simulated."
            )

        if (
            self.outcome_source == OutcomeSource.DATABASE
            and self.outcome_status
            == RecoveryOutcomeStatus.SIMULATED
        ):

            raise ValueError(
                "Invalid database outcome classification."
            )

        required_reasons = {
            OutcomeReason.EXECUTION_NOT_AUTHORIZED,
            OutcomeReason.EXECUTION_NOT_PERFORMED,
            OutcomeReason.ATTRIBUTION_NOT_VERIFIED,
            OutcomeReason.OUTCOME_NOT_VERIFIED,
            OutcomeReason.LEARNING_DISABLED,
            OutcomeReason.DEPLOYMENT_NOT_APPROVED,
        }

        if not required_reasons.issubset(
            self.reasons
        ):

            raise ValueError(
                "Required reward safety reasons are missing."
            )

        if len(set(self.reasons)) != len(self.reasons):

            raise ValueError(
                "Duplicate reward reasons."
            )

        return self