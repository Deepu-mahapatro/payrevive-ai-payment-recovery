"""Define structured recovery decisions and explanations."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)


RecoveryAction = Literal[
    "IMMEDIATE_RETRY",
    "DELAYED_RETRY",
    "SWITCH_PAYMENT_METHOD",
    "REQUEST_REAUTHENTICATION",
    "NOTIFY_CUSTOMER",
    "WAIT_FOR_BANK_RECOVERY",
    "MANUAL_REVIEW",
    "STOP_RETRY",
]


class RecoveryActionScore(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        frozen=True,
        allow_inf_nan=False,
    )

    action: str

    alpha: float = Field(gt=0)

    beta: float = Field(gt=0)

    sampled_probability: float = Field(
        ge=0,
        le=1,
    )

    posterior_mean: float = Field(
        ge=0,
        le=1,
    )

    observations: int = Field(ge=0)

    mean_observed_cost: float | None = Field(
        default=None,
        ge=0,
    )


class RecoveryDecisionExplanation(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        allow_inf_nan=False,
    )

    summary: str

    selection_reason: str

    block_reasons: list[str] = Field(
        default_factory=list
    )

    excluded_actions: dict[str, list[str]] = Field(
        default_factory=dict
    )

    probability_limitation: str = (
        "Thompson Sampling scores represent sampled "
        "posterior probabilities, not guaranteed "
        "payment recovery outcomes."
    )


class RecoveryDecisionResponse(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        allow_inf_nan=False,
    )

    decision_id: UUID

    payment_id: str

    order_id: str | None = None

    prediction_id: str | None = None

    decision_source: Literal[
        "DATABASE",
        "CONTROLLED_SIMULATION",
    ]

    decision_status: Literal[
        "RECOVERY_RECOMMENDED",
        "MANUAL_REVIEW_REQUIRED",
        "STOP_RETRY",
        "DECISION_FAILED",
    ]

    eligibility_status: Literal[
        "ELIGIBLE",
        "BLOCKED",
        "TERMINAL",
    ]

    selected_action: str

    selection_method: str

    eligible_actions: list[str]

    excluded_actions: dict[str, list[str]] = Field(
        default_factory=dict
    )

    policy_version: str | None = None

    model_version: str | None = None

    predicted_cause: str | None = None

    diagnosis_status: str | None = None

    diagnosis_confidence: float | None = Field(
        default=None,
        ge=0,
        le=1,
    )

    payment_amount_paise: int = Field(gt=0)

    outstanding_amount_paise: int | None = Field(
        default=None,
        ge=0,
    )

    currency: str

    context: dict[str, str] | None = None

    context_key: str | None = None

    sampled_probability: float | None = Field(
        default=None,
        ge=0,
        le=1,
    )

    posterior_mean: float | None = Field(
        default=None,
        ge=0,
        le=1,
    )

    action_scores: list[RecoveryActionScore] = Field(
        default_factory=list
    )

    minimum_delay_minutes: int | None = Field(
        default=None,
        ge=0,
    )

    explanation: RecoveryDecisionExplanation

    learning_allowed: Literal[False] = False

    feedback_expected: Literal[False] = False

    simulation_only: Literal[True] = True

    recovery_blocked: Literal[True] = True

    execution_authorized: Literal[False] = False

    automatic_payment_retry_allowed: Literal[False] = False

    manual_review_required: Literal[True] = True

    deployment_status: Literal[
        "NOT_APPROVED"
    ] = "NOT_APPROVED"

    latency_ms: float = Field(ge=0)

    created_at: datetime

    @model_validator(mode="after")
    def validate_decision(self):

        if self.selected_action not in self.eligible_actions:

            raise ValueError(
                "Selected action is not eligible."
            )

        if len(self.eligible_actions) != len(
            set(self.eligible_actions)
        ):

            raise ValueError(
                "Duplicate eligible actions."
            )

        if self.decision_status == "RECOVERY_RECOMMENDED":

            if (
                self.eligibility_status != "ELIGIBLE"
                or self.context is None
                or self.context_key is None
                or not self.action_scores
                or self.sampled_probability is None
                or self.posterior_mean is None
            ):

                raise ValueError(
                    "Incomplete recovery recommendation."
                )

            scored_actions = [
                score.action
                for score in self.action_scores
            ]

            if sorted(scored_actions) != sorted(
                self.eligible_actions
            ):

                raise ValueError(
                    "Action score eligibility mismatch."
                )

            best = self.action_scores[0]

            if (
                best.action != self.selected_action
                or best.sampled_probability
                != self.sampled_probability
                or best.posterior_mean
                != self.posterior_mean
            ):

                raise ValueError(
                    "Selected action score mismatch."
                )

        else:

            expected_action = (
                "STOP_RETRY"
                if self.decision_status == "STOP_RETRY"
                else "MANUAL_REVIEW"
            )

            if self.eligible_actions != [
                expected_action
            ]:

                raise ValueError(
                    "Invalid safety routing."
                )

            if (
                self.action_scores
                or self.sampled_probability is not None
                or self.posterior_mean is not None
                or self.context is not None
                or self.context_key is not None
            ):

                raise ValueError(
                    "Safety decisions cannot contain "
                    "policy selection scores."
                )

        return self