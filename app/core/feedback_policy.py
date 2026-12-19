"""Safety policy for recovery feedback and learning."""

from dataclasses import dataclass
from typing import Final


FEEDBACK_SCHEMA_VERSION: Final[str] = "1.0.0"

FEEDBACK_ENABLED: Final[bool] = False

LIVE_LEARNING_ENABLED: Final[bool] = False

POSTERIOR_UPDATES_ENABLED: Final[bool] = False

CONTROLLED_LEARNING_ENABLED: Final[bool] = False

SIMULATION_ONLY: Final[bool] = True

DEPLOYMENT_STATUS: Final[str] = "NOT_APPROVED"

SUCCESS_REWARD: Final[int] = 1

FAILURE_REWARD: Final[int] = 0

INITIAL_ALPHA: Final[float] = 1.0

INITIAL_BETA: Final[float] = 1.0

FEEDBACK_CACHE_TTL_SECONDS: Final[int] = 300


NON_LEARNING_OUTCOMES: Final[frozenset[str]] = frozenset(
    {
        "PENDING",
        "BLOCKED",
        "STOPPED",
        "SIMULATED",
        "UNKNOWN",
    }
)


POTENTIAL_LEARNING_OUTCOMES: Final[
    frozenset[str]
] = frozenset(
    {
        "SUCCESS",
        "FAILED",
    }
)


@dataclass(frozen=True, slots=True)
class FeedbackPolicy:

    schema_version: str = FEEDBACK_SCHEMA_VERSION

    feedback_enabled: bool = FEEDBACK_ENABLED

    live_learning_enabled: bool = LIVE_LEARNING_ENABLED

    posterior_updates_enabled: bool = (
        POSTERIOR_UPDATES_ENABLED
    )

    controlled_learning_enabled: bool = (
        CONTROLLED_LEARNING_ENABLED
    )

    simulation_only: bool = SIMULATION_ONLY

    deployment_status: str = DEPLOYMENT_STATUS

    success_reward: int = SUCCESS_REWARD

    failure_reward: int = FAILURE_REWARD

    initial_alpha: float = INITIAL_ALPHA

    initial_beta: float = INITIAL_BETA

    cache_ttl_seconds: int = (
        FEEDBACK_CACHE_TTL_SECONDS
    )

    def __post_init__(self):

        if self.schema_version != FEEDBACK_SCHEMA_VERSION:

            raise ValueError(
                "Unsupported feedback schema version."
            )

        if self.feedback_enabled is not False:

            raise ValueError(
                "Feedback processing is disabled."
            )

        if self.live_learning_enabled is not False:

            raise ValueError(
                "Live learning is disabled."
            )

        if self.posterior_updates_enabled is not False:

            raise ValueError(
                "Posterior updates are disabled."
            )

        if self.controlled_learning_enabled is not False:

            raise ValueError(
                "Controlled learning is not yet enabled."
            )

        if self.simulation_only is not True:

            raise ValueError(
                "Simulation-only mode is required."
            )

        if self.deployment_status != "NOT_APPROVED":

            raise ValueError(
                "Deployment is not approved."
            )

        if (
            type(self.success_reward) is not int
            or self.success_reward != 1
        ):

            raise ValueError(
                "Success reward must be one."
            )

        if (
            type(self.failure_reward) is not int
            or self.failure_reward != 0
        ):

            raise ValueError(
                "Failure reward must be zero."
            )

        if (
            type(self.initial_alpha) not in (int, float)
            or self.initial_alpha != 1.0
        ):

            raise ValueError(
                "Initial alpha must be one."
            )

        if (
            type(self.initial_beta) not in (int, float)
            or self.initial_beta != 1.0
        ):

            raise ValueError(
                "Initial beta must be one."
            )

        if (
            type(self.cache_ttl_seconds) is not int
            or self.cache_ttl_seconds
            != FEEDBACK_CACHE_TTL_SECONDS
        ):

            raise ValueError(
                "Invalid feedback cache TTL."
            )

    def allows_learning(
        self,
        *,
        outcome_status: str,
    ) -> bool:

        return (
            self.feedback_enabled
            and self.live_learning_enabled
            and self.posterior_updates_enabled
            and not self.simulation_only
            and self.deployment_status == "APPROVED"
            and outcome_status
            in POTENTIAL_LEARNING_OUTCOMES
        )


feedback_policy = FeedbackPolicy()