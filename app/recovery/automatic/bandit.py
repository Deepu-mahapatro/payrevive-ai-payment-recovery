"""Test-only contextual Thompson Sampling primitives."""

from dataclasses import dataclass
from random import Random
from math import isfinite


@dataclass(frozen=True)
class Posterior:
    alpha: float = 1.0
    beta: float = 1.0

    def __post_init__(self):
        if not (
            isfinite(self.alpha)
            and isfinite(self.beta)
            and self.alpha > 0
            and self.beta > 0
        ):
            raise ValueError("Invalid posterior")


def select_action(
    eligible: tuple[str, ...],
    posteriors: dict[str, Posterior],
    seed: int | None = None,
) -> dict:

    if not eligible:
        raise ValueError("No eligible recovery actions")

    rng = Random(seed)

    scores = {}

    for action in eligible:
        posterior = posteriors.get(
            action,
            Posterior(),
        )

        scores[action] = rng.betavariate(
            posterior.alpha,
            posterior.beta,
        )

    selected = max(scores, key=scores.get)

    return {
        "selected_action": selected,
        "selection_method": "CONTEXTUAL_THOMPSON_SAMPLING",
        "action_scores": [
            {
                "action": action,
                "sampled_probability": score,
            }
            for action, score in scores.items()
        ],
        "environment": "TEST",
    }


def update_posterior(
    posterior: Posterior,
    reward: float,
    *,
    environment: str,
    outcome_verified: bool,
    attribution_verified: bool,
) -> Posterior:

    if environment != "TEST":
        raise ValueError("Only Test Mode learning is permitted")

    if not outcome_verified or not attribution_verified:
        raise ValueError("Verified outcome required")

    if not isfinite(reward) or not 0 <= reward <= 1:
        raise ValueError("Reward must be between zero and one")

    return Posterior(
        alpha=posterior.alpha + reward,
        beta=posterior.beta + 1 - reward,
    )
