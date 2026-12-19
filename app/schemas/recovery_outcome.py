"""Recovery outcome and feedback data contracts."""

from datetime import datetime
from enum import Enum
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)


class RecoveryOutcomeStatus(str, Enum):

    PENDING = "PENDING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    STOPPED = "STOPPED"
    SIMULATED = "SIMULATED"
    UNKNOWN = "UNKNOWN"


class OutcomeSource(str, Enum):

    DATABASE = "DATABASE"
    CONTROLLED_SIMULATION = "CONTROLLED_SIMULATION"


class FeedbackStatus(str, Enum):

    NOT_ELIGIBLE = "NOT_ELIGIBLE"
    PENDING = "PENDING"
    ELIGIBLE = "ELIGIBLE"
    PROCESSED = "PROCESSED"
    REJECTED = "REJECTED"


class LearningMode(str, Enum):

    DISABLED = "DISABLED"
    CONTROLLED_SIMULATION = "CONTROLLED_SIMULATION"


class OutcomeReason(str, Enum):

    PAYMENT_PENDING = "PAYMENT_PENDING"

    PAYMENT_RECOVERED = "PAYMENT_RECOVERED"

    PAYMENT_NOT_RECOVERED = "PAYMENT_NOT_RECOVERED"

    EXECUTION_BLOCKED = "EXECUTION_BLOCKED"

    EXECUTION_STOPPED = "EXECUTION_STOPPED"

    SIMULATION_ONLY = "SIMULATION_ONLY"

    EXECUTION_NOT_AUTHORIZED = (
        "EXECUTION_NOT_AUTHORIZED"
    )

    EXECUTION_NOT_PERFORMED = (
        "EXECUTION_NOT_PERFORMED"
    )

    ATTRIBUTION_NOT_VERIFIED = (
        "ATTRIBUTION_NOT_VERIFIED"
    )

    OUTCOME_NOT_VERIFIED = (
        "OUTCOME_NOT_VERIFIED"
    )

    LEARNING_DISABLED = "LEARNING_DISABLED"

    DEPLOYMENT_NOT_APPROVED = (
        "DEPLOYMENT_NOT_APPROVED"
    )

    INSUFFICIENT_EVIDENCE = (
        "INSUFFICIENT_EVIDENCE"
    )

    DUPLICATE_FEEDBACK = "DUPLICATE_FEEDBACK"


class RecoveryOutcomeRequest(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
    )

    payment_id: str = Field(
        pattern=r"^pay_[A-Za-z0-9_-]{1,96}$",
        max_length=100,
    )

    decision_id: UUID

    execution_id: UUID


class RecoveryOutcomeResult(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
    )

    outcome_id: UUID

    payment_id: str = Field(
        pattern=r"^pay_[A-Za-z0-9_-]{1,96}$",
        max_length=100,
    )

    decision_id: UUID

    execution_id: UUID

    order_id: str | None = Field(
        default=None,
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

    feedback_status: FeedbackStatus

    outstanding_amount_paise: int | None = Field(
        default=None,
        ge=0,
    )

    recovered_amount_paise: int = Field(
        default=0,
        ge=0,
    )

    currency: str = Field(
        default="INR",
        pattern=r"^[A-Z]{3}$",
    )

    outcome_verified: bool = False

    attribution_verified: bool = False

    simulation_only: bool = True

    execution_authorized: bool = False

    execution_performed: bool = False

    learning_allowed: bool = False

    feedback_expected: bool = False

    posterior_updated: bool = False

    reward: int | None = Field(
        default=None,
        ge=0,
        le=1,
    )

    learning_mode: LearningMode = (
        LearningMode.DISABLED
    )

    deployment_status: str = Field(
        default="NOT_APPROVED",
        pattern=r"^NOT_APPROVED$",
    )

    reasons: tuple[OutcomeReason, ...] = Field(
        min_length=1,
    )

    observed_at: datetime

    @model_validator(mode="after")
    def validate_outcome_safety(self):

        if self.observed_at.utcoffset() is None:

            raise ValueError(
                "Outcome timestamp must be timezone-aware."
            )

        if not self.simulation_only:

            raise ValueError(
                "Only simulation-mode outcomes are supported."
            )

        if self.execution_authorized:

            raise ValueError(
                "Live execution authorization is disabled."
            )

        if self.execution_performed:

            raise ValueError(
                "Live execution is not supported."
            )

        if self.learning_allowed:

            raise ValueError(
                "Live learning is disabled."
            )

        if self.feedback_expected:

            raise ValueError(
                "Live feedback is disabled."
            )

        if self.posterior_updated:

            raise ValueError(
                "Posterior updates are disabled."
            )

        if self.reward is not None:

            raise ValueError(
                "Learning rewards are disabled."
            )

        if self.learning_mode != LearningMode.DISABLED:

            raise ValueError(
                "Learning mode must remain disabled."
            )

        if self.attribution_verified:

            raise ValueError(
                "Live recovery attribution is unavailable."
            )

        if self.recovered_amount_paise != 0:

            raise ValueError(
                "No recovered amount can be attributed "
                "to an unperformed execution."
            )

        if self.feedback_status != FeedbackStatus.NOT_ELIGIBLE:

            raise ValueError(
                "Current outcomes are not eligible "
                "for learning feedback."
            )

        if self.outcome_status in (
            RecoveryOutcomeStatus.SUCCESS,
            RecoveryOutcomeStatus.FAILED,
        ):

            raise ValueError(
                "Genuine recovery success or failure "
                "requires an authorized execution."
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
                "Stored outcomes cannot be classified "
                "as controlled simulations."
            )

        return self