"""Recovery outcome classification contracts."""

from typing import Literal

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


class OutcomeClassificationRequest(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
    )

    outcome_source: OutcomeSource

    execution_status: Literal[
        "STOPPED",
        "BLOCKED",
        "SIMULATED",
        "MANUAL_REVIEW_REQUIRED",
    ]

    payment_status: str | None = Field(
        default=None,
        max_length=50,
    )

    order_status: str | None = Field(
        default=None,
        max_length=50,
    )

    outstanding_amount_paise: int | None = Field(
        default=None,
        ge=0,
    )

    simulation_only: Literal[True] = True

    execution_authorized: Literal[False] = False

    execution_performed: Literal[False] = False

    learning_allowed: Literal[False] = False

    feedback_expected: Literal[False] = False

    deployment_status: Literal[
        "NOT_APPROVED"
    ] = "NOT_APPROVED"

    @model_validator(mode="after")
    def validate_execution_source(self):

        if (
            self.outcome_source == OutcomeSource.DATABASE
            and self.execution_status not in (
                "STOPPED",
                "BLOCKED",
            )
        ):

            raise ValueError(
                "Unsupported stored execution status."
            )

        return self


class OutcomeClassificationResult(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
    )

    outcome_source: OutcomeSource

    outcome_status: RecoveryOutcomeStatus

    feedback_status: Literal[
        FeedbackStatus.NOT_ELIGIBLE
    ] = FeedbackStatus.NOT_ELIGIBLE

    outcome_verified: bool = False

    attribution_verified: Literal[False] = False

    simulation_only: Literal[True] = True

    execution_authorized: Literal[False] = False

    execution_performed: Literal[False] = False

    learning_allowed: Literal[False] = False

    feedback_expected: Literal[False] = False

    posterior_updated: Literal[False] = False

    recovered_amount_paise: Literal[0] = 0

    reward: None = None

    learning_mode: Literal[
        LearningMode.DISABLED
    ] = LearningMode.DISABLED

    deployment_status: Literal[
        "NOT_APPROVED"
    ] = "NOT_APPROVED"

    reasons: tuple[OutcomeReason, ...] = Field(
        min_length=1,
    )

    @model_validator(mode="after")
    def validate_classification(self):

        if self.outcome_status in (
            RecoveryOutcomeStatus.SUCCESS,
            RecoveryOutcomeStatus.FAILED,
        ):

            raise ValueError(
                "Genuine recovery outcomes are not "
                "supported in simulation mode."
            )

        if self.outcome_source == OutcomeSource.DATABASE:

            if self.outcome_status not in (
                RecoveryOutcomeStatus.STOPPED,
                RecoveryOutcomeStatus.BLOCKED,
            ):

                raise ValueError(
                    "Invalid stored outcome classification."
                )

        elif (
            self.outcome_status
            != RecoveryOutcomeStatus.SIMULATED
        ):

            raise ValueError(
                "Controlled outcomes must be simulated."
            )

        if self.outcome_verified:

            raise ValueError(
                "Classification alone cannot verify "
                "a recovery outcome."
            )

        required_reasons = {
            OutcomeReason.LEARNING_DISABLED,
            OutcomeReason.EXECUTION_NOT_AUTHORIZED,
            OutcomeReason.EXECUTION_NOT_PERFORMED,
            OutcomeReason.ATTRIBUTION_NOT_VERIFIED,
            OutcomeReason.DEPLOYMENT_NOT_APPROVED,
            OutcomeReason.OUTCOME_NOT_VERIFIED,
        }

        if not required_reasons.issubset(
            self.reasons
        ):

            raise ValueError(
                "Required safety reasons are missing."
            )

        if len(set(self.reasons)) != len(self.reasons):

            raise ValueError(
                "Duplicate outcome reasons."
            )

        expected_reason = {
            RecoveryOutcomeStatus.STOPPED:
                OutcomeReason.EXECUTION_STOPPED,

            RecoveryOutcomeStatus.BLOCKED:
                OutcomeReason.EXECUTION_BLOCKED,

            RecoveryOutcomeStatus.SIMULATED:
                OutcomeReason.SIMULATION_ONLY,
        }[self.outcome_status]

        if expected_reason not in self.reasons:

            raise ValueError(
                "Outcome classification reason is missing."
            )

        return self