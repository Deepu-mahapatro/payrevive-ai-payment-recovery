"""Define isolated recovery learning contracts."""

from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)


class ControlledLearningEvent(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        hide_input_in_errors=True,
    )

    event_id: UUID

    action: str = Field(
        pattern=r"^[A-Z][A-Z0-9_]{1,49}$"
    )

    reward: int = Field(
        ge=0,
        le=1,
        strict=True,
    )

    source: Literal[
        "CONTROLLED_SYNTHETIC"
    ] = "CONTROLLED_SYNTHETIC"

    simulation_only: Literal[True] = True

    live_learning_allowed: Literal[False] = False

    deployment_status: Literal[
        "NOT_APPROVED"
    ] = "NOT_APPROVED"

    @model_validator(mode="before")
    @classmethod
    def validate_safety_flags(cls, data):

        if isinstance(data, dict):

            for field, expected in (
                ("simulation_only", True),
                ("live_learning_allowed", False),
            ):

                if field in data and data[field] is not expected:

                    raise ValueError(
                        f"Invalid safety flag: {field}"
                    )

        return data


class PosteriorState(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
    )

    action: str = Field(
        pattern=r"^[A-Z][A-Z0-9_]{1,49}$"
    )

    alpha: int = Field(default=1, ge=1)

    beta: int = Field(default=1, ge=1)

    successes: int = Field(default=0, ge=0)

    failures: int = Field(default=0, ge=0)

    processed_events: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_posterior(self):

        if self.alpha != 1 + self.successes:

            raise ValueError(
                "Alpha does not match success count."
            )

        if self.beta != 1 + self.failures:

            raise ValueError(
                "Beta does not match failure count."
            )

        if self.processed_events != (
            self.successes + self.failures
        ):

            raise ValueError(
                "Processed event count mismatch."
            )

        return self

    @property
    def expected_success_probability(self) -> float:

        return self.alpha / (
            self.alpha + self.beta
        )


class ControlledLearningResult(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
    )

    event_id: UUID

    action: str

    reward: int = Field(ge=0, le=1)

    status: Literal[
        "APPLIED",
        "DUPLICATE",
    ]

    previous_state: PosteriorState

    current_state: PosteriorState

    alpha_increment: int = Field(ge=0, le=1)

    beta_increment: int = Field(ge=0, le=1)

    learning_mode: Literal[
        "CONTROLLED_SIMULATION"
    ] = "CONTROLLED_SIMULATION"

    simulation_only: Literal[True] = True

    live_learning_allowed: Literal[False] = False

    production_posterior_updated: Literal[False] = False

    deployment_status: Literal[
        "NOT_APPROVED"
    ] = "NOT_APPROVED"

    @model_validator(mode="after")
    def validate_transition(self):

        previous = self.previous_state

        current = self.current_state

        if (
            previous.action != self.action
            or current.action != self.action
        ):

            raise ValueError(
                "Posterior action mismatch."
            )

        expected_alpha = (
            self.reward
            if self.status == "APPLIED"
            else 0
        )

        expected_beta = (
            1 - self.reward
            if self.status == "APPLIED"
            else 0
        )

        if self.alpha_increment != expected_alpha:

            raise ValueError(
                "Invalid Alpha increment."
            )

        if self.beta_increment != expected_beta:

            raise ValueError(
                "Invalid Beta increment."
            )

        if current.alpha != (
            previous.alpha + expected_alpha
        ):

            raise ValueError(
                "Invalid Alpha transition."
            )

        if current.beta != (
            previous.beta + expected_beta
        ):

            raise ValueError(
                "Invalid Beta transition."
            )

        return self