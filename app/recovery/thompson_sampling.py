
"""Context-aware Thompson Sampling for recovery recommendations."""

import json
import math

from copy import deepcopy
from numbers import Real
from typing import Any

from app.recovery.action_space import (
    LEARNABLE_ACTIONS,
    FAILURE_CAUSE_ACTION_MAPPING,
)

from app.recovery.posterior_state import (
    get_action_posterior,
    validate_policy_state,
)


SELECTION_METHOD = (
    "CONTEXT_AWARE_ENHANCED_THOMPSON_SAMPLING"
)

SELECTION_RESPONSE_FIELDS = frozenset({
    "selected_action",
    "selection_method",
    "context_key",
    "eligible_actions",
    "sampled_probability",
    "posterior_mean",
    "action_scores",
    "automatic_payment_retry_allowed",
})

ACTION_SCORE_FIELDS = frozenset({
    "action",
    "alpha",
    "beta",
    "sampled_probability",
    "posterior_mean",
    "observations",
    "mean_observed_cost",
})


def validate_context_key(
    context_key: Any,
) -> str:
    """Validate the standardized recovery context key."""

    if not isinstance(context_key, str):
        raise ValueError(
            "Context key must be a string."
        )

    if not context_key.strip():
        raise ValueError(
            "Context key cannot be empty."
        )

    try:
        dimensions = json.loads(context_key)

    except (ValueError, TypeError) as error:
        raise ValueError(
            "Context key contains invalid JSON."
        ) from error

    if (
        not isinstance(dimensions, list)
        or len(dimensions) != 6
        or not all(
            isinstance(value, str)
            for value in dimensions
        )
    ):
        raise ValueError(
            "Context key must contain six string dimensions."
        )

    (
        failure_cause,
        payment_method,
        bank_reliability,
        customer_reliability,
        amount_bucket,
        attempt_bucket,
    ) = dimensions

    if failure_cause not in FAILURE_CAUSE_ACTION_MAPPING:
        raise ValueError(
            "Unsupported context failure cause."
        )

    if payment_method not in {
        "CARD",
        "NETBANKING",
        "UPI",
        "WALLET",
        "OTHER",
    }:
        raise ValueError(
            "Unsupported context payment method."
        )

    reliability_buckets = {
        "LOW",
        "MEDIUM",
        "HIGH",
    }

    if bank_reliability not in reliability_buckets:
        raise ValueError(
            "Invalid bank reliability bucket."
        )

    if customer_reliability not in reliability_buckets:
        raise ValueError(
            "Invalid customer reliability bucket."
        )

    if amount_bucket not in reliability_buckets:
        raise ValueError(
            "Invalid amount bucket."
        )

    if not attempt_bucket.strip():
        raise ValueError(
            "Invalid attempt bucket."
        )

    canonical_key = json.dumps(
        dimensions,
        separators=(",", ":"),
    )

    if context_key != canonical_key:
        raise ValueError(
            "Context key is not in canonical format."
        )

    return context_key


def validate_eligible_actions(
    eligible_actions: Any,
) -> list[str]:
    """Validate and normalize eligible learning actions."""

    if not isinstance(
        eligible_actions,
        (list, tuple),
    ):
        raise ValueError(
            "Eligible actions must be a list or tuple."
        )

    if not eligible_actions:
        raise ValueError(
            "No eligible recovery actions available."
        )

    for action in eligible_actions:

        if (
            not isinstance(action, str)
            or action not in LEARNABLE_ACTIONS
        ):
            raise ValueError(
                "Non-learnable action supplied "
                "to Thompson Sampling."
            )

    return sorted(set(eligible_actions))


def validate_random_generator(
    rng: Any,
) -> None:
    """Require a compatible Beta sampling generator."""

    if not callable(
        getattr(rng, "beta", None)
    ):
        raise ValueError(
            "Random generator must provide a callable "
            "beta sampling method."
        )


def validate_probability(
    value: Any,
    name: str,
) -> float:
    """Validate a finite probability between zero and one."""

    if (
        not isinstance(value, Real)
        or isinstance(value, bool)
    ):
        raise ValueError(
            f"{name} must be numeric."
        )

    probability = float(value)

    if (
        not math.isfinite(probability)
        or not 0.0 <= probability <= 1.0
    ):
        raise ValueError(
            f"{name} must be between zero and one."
        )

    return probability


def sample_action_probability(
    alpha: float,
    beta: float,
    rng: Any,
) -> float:
    """Sample a valid recovery probability."""

    for value in (alpha, beta):

        if (
            not isinstance(value, Real)
            or isinstance(value, bool)
            or not math.isfinite(float(value))
            or value <= 0
        ):
            raise ValueError(
                "Invalid posterior parameters."
            )

    validate_random_generator(rng)

    sampled_probability = rng.beta(
        alpha,
        beta,
    )

    return validate_probability(
        sampled_probability,
        "Sampled probability",
    )


def calculate_action_score(
    action: str,
    posterior: dict[str, Any],
    rng: Any,
) -> dict[str, Any]:
    """Calculate sampling and observation metadata."""

    if (
        not isinstance(action, str)
        or action not in LEARNABLE_ACTIONS
    ):
        raise ValueError(
            "Unsupported learning action."
        )

    alpha = float(posterior["alpha"])

    beta = float(posterior["beta"])

    observations = int(
        posterior["observations"]
    )

    sampled_probability = (
        sample_action_probability(
            alpha,
            beta,
            rng,
        )
    )

    posterior_mean = validate_probability(
        alpha / (alpha + beta),
        "Posterior mean",
    )

    mean_observed_cost = (
        float(
            posterior["total_cost"]
            / observations
        )
        if observations > 0
        else None
    )

    if mean_observed_cost is not None:

        if (
            not math.isfinite(mean_observed_cost)
            or mean_observed_cost < 0
        ):
            raise ValueError(
                "Invalid mean observed recovery cost."
            )

    return {
        "action": action,
        "alpha": alpha,
        "beta": beta,
        "sampled_probability": sampled_probability,
        "posterior_mean": posterior_mean,
        "observations": observations,
        "mean_observed_cost": mean_observed_cost,
    }


def rank_action_scores(
    action_scores: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Rank sampled probabilities with stable tie-breaking."""

    if not action_scores:
        raise ValueError(
            "No action scores available."
        )

    for score in action_scores:

        validate_probability(
            score["sampled_probability"],
            "Sampled probability",
        )

    return sorted(
        action_scores,
        key=lambda score: (
            -score["sampled_probability"],
            score["action"],
        ),
    )


def validate_selection_response(
    response: dict[str, Any],
) -> None:
    """Validate the complete selection response."""

    if not isinstance(response, dict):
        raise ValueError(
            "Selection response must be a dictionary."
        )

    if set(response) != SELECTION_RESPONSE_FIELDS:
        raise ValueError(
            "Invalid selection response fields."
        )

    validate_context_key(
        response["context_key"]
    )

    eligible_actions = validate_eligible_actions(
        response["eligible_actions"]
    )

    if response["eligible_actions"] != eligible_actions:
        raise ValueError(
            "Eligible actions are not normalized."
        )

    if response["selected_action"] not in eligible_actions:
        raise ValueError(
            "Selected action is not eligible."
        )

    if response["selection_method"] != SELECTION_METHOD:
        raise ValueError(
            "Invalid selection method."
        )

    if response["automatic_payment_retry_allowed"] is not False:
        raise ValueError(
            "Automatic payment retry must remain disabled."
        )

    validate_probability(
        response["sampled_probability"],
        "Selected sampled probability",
    )

    validate_probability(
        response["posterior_mean"],
        "Selected posterior mean",
    )

    action_scores = response["action_scores"]

    if (
        not isinstance(action_scores, list)
        or len(action_scores) != len(eligible_actions)
    ):
        raise ValueError(
            "Invalid action score collection."
        )

    scored_actions = []

    for score in action_scores:

        if (
            not isinstance(score, dict)
            or set(score) != ACTION_SCORE_FIELDS
        ):
            raise ValueError(
                "Invalid action score fields."
            )

        action = score["action"]

        if action not in eligible_actions:
            raise ValueError(
                "Ineligible action score detected."
            )

        scored_actions.append(action)

        alpha = score["alpha"]

        beta = score["beta"]

        for parameter in (alpha, beta):

            if (
                not isinstance(parameter, Real)
                or isinstance(parameter, bool)
                or not math.isfinite(float(parameter))
                or parameter <= 0
            ):
                raise ValueError(
                    "Invalid action posterior parameters."
                )

        validate_probability(
            score["sampled_probability"],
            "Action sampled probability",
        )

        validate_probability(
            score["posterior_mean"],
            "Action posterior mean",
        )

        if not math.isclose(
            score["posterior_mean"],
            alpha / (alpha + beta),
            rel_tol=1e-12,
            abs_tol=1e-12,
        ):
            raise ValueError(
                "Posterior mean is inconsistent."
            )

        observations = score["observations"]

        if (
            not isinstance(observations, int)
            or isinstance(observations, bool)
            or observations < 0
        ):
            raise ValueError(
                "Invalid observation count."
            )

        cost = score["mean_observed_cost"]

        if observations == 0:

            if cost is not None:
                raise ValueError(
                    "Unobserved actions must not have "
                    "an observed mean cost."
                )

        else:

            if (
                not isinstance(cost, Real)
                or isinstance(cost, bool)
                or not math.isfinite(float(cost))
                or cost < 0
            ):
                raise ValueError(
                    "Invalid observed mean cost."
                )

    if sorted(scored_actions) != eligible_actions:
        raise ValueError(
            "Action scores do not match eligible actions."
        )

    if action_scores != rank_action_scores(action_scores):
        raise ValueError(
            "Action scores are incorrectly ranked."
        )

    best_action = action_scores[0]

    if (
        response["selected_action"]
        != best_action["action"]
    ):
        raise ValueError(
            "Selected action is not the highest-ranked action."
        )

    if (
        response["sampled_probability"]
        != best_action["sampled_probability"]
    ):
        raise ValueError(
            "Selected sampled probability is inconsistent."
        )

    if (
        response["posterior_mean"]
        != best_action["posterior_mean"]
    ):
        raise ValueError(
            "Selected posterior mean is inconsistent."
        )


def select_action(
    context_key: str,
    eligible_actions: list[str] | tuple[str, ...],
    policy_state: dict[str, Any],
    rng: Any,
) -> dict[str, Any]:
    """Select an eligible recovery action without learning."""

    context_key = validate_context_key(
        context_key
    )

    actions = validate_eligible_actions(
        eligible_actions
    )

    validate_random_generator(rng)

    validate_policy_state(policy_state)

    # Use temporary state to prevent partial updates.
    working_state = deepcopy(policy_state)

    action_scores = []

    # Sample actions in alphabetical order.
    for action in actions:

        posterior = get_action_posterior(
            working_state,
            context_key,
            action,
        )

        score = calculate_action_score(
            action,
            posterior,
            rng,
        )

        action_scores.append(score)

    ranked_scores = rank_action_scores(
        action_scores
    )

    best_action = ranked_scores[0]

    response = {
        "selected_action": best_action["action"],
        "selection_method": SELECTION_METHOD,
        "context_key": context_key,
        "eligible_actions": actions,
        "sampled_probability": (
            best_action["sampled_probability"]
        ),
        "posterior_mean": (
            best_action["posterior_mean"]
        ),
        "action_scores": ranked_scores,
        "automatic_payment_retry_allowed": False,
    }

    validate_selection_response(response)

    validate_policy_state(working_state)

    # Commit only newly initialized posteriors.
    existing_posteriors = (
        policy_state["posteriors"]
    )

    initialized_posteriors = (
        working_state["posteriors"][context_key]
    )

    if context_key not in existing_posteriors:

        existing_posteriors[context_key] = (
            deepcopy(initialized_posteriors)
        )

    else:

        for action in actions:

            if action not in existing_posteriors[context_key]:

                existing_posteriors[context_key][action] = (
                    deepcopy(initialized_posteriors[action])
                )

    return response
