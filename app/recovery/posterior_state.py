
"""Posterior state management for contextual payment recovery."""

import json
import math

from collections.abc import Mapping
from copy import deepcopy
from numbers import Integral, Real
from typing import Any

import numpy as np

from scipy.stats import beta as beta_distribution

from app.recovery.action_space import (
    RECOVERY_POLICY_VERSION,
    LEARNABLE_ACTIONS,
)

from app.recovery.context_builder import (
    RECOVERY_CONTEXT_DIMENSIONS,
    validate_context,
    generate_context_key,
)


# Preserve original posterior priors
PRIOR_ALPHA = 1.0

PRIOR_BETA = 1.0

CREDIBLE_INTERVAL_LOWER = 0.025

CREDIBLE_INTERVAL_UPPER = 0.975


POSTERIOR_FIELDS = (
    "alpha",
    "beta",
    "observations",
    "successes",
    "failures",
    "total_cost",
    "total_recovered_amount",
    "total_recovery_time_minutes",
)


POLICY_COUNTER_FIELDS = (
    "total_decisions",
    "total_feedback",
    "total_learning_updates",
    "total_successes",
    "total_failures",
)


POLICY_FINANCIAL_FIELDS = (
    "total_recovery_cost",
    "total_recovered_amount",
    "total_recovery_time_minutes",
)


POLICY_STATE_FIELDS = (
    "policy_version",
    "posteriors",
    "pending_decisions",
    "processed_feedback",
    *POLICY_COUNTER_FIELDS,
    *POLICY_FINANCIAL_FIELDS,
)


class PosteriorStateError(ValueError):
    """Represent an invalid posterior or policy state."""


def create_policy_state() -> dict[str, Any]:
    """Create an independent recovery policy state."""

    return {
        "policy_version": RECOVERY_POLICY_VERSION,
        "posteriors": {},
        "pending_decisions": {},
        "processed_feedback": {},
        "total_decisions": 0,
        "total_feedback": 0,
        "total_learning_updates": 0,
        "total_successes": 0,
        "total_failures": 0,
        "total_recovery_cost": 0.0,
        "total_recovered_amount": 0.0,
        "total_recovery_time_minutes": 0.0,
    }


def create_action_posterior() -> dict[str, Any]:
    """Create an independent action posterior."""

    return {
        "alpha": PRIOR_ALPHA,
        "beta": PRIOR_BETA,
        "observations": 0,
        "successes": 0,
        "failures": 0,
        "total_cost": 0.0,
        "total_recovered_amount": 0.0,
        "total_recovery_time_minutes": 0.0,
    }


def validate_nonnegative_integer(
    value: Any,
    name: str,
) -> int:
    """Validate a nonnegative integer counter."""

    if (
        isinstance(value, (bool, np.bool_))
        or not isinstance(value, Integral)
        or value < 0
    ):
        raise PosteriorStateError(
            f"Invalid integer counter: {name}"
        )

    return int(value)


def validate_nonnegative_number(
    value: Any,
    name: str,
) -> float:
    """Validate a finite nonnegative number."""

    if (
        isinstance(value, (bool, np.bool_))
        or not isinstance(value, Real)
    ):
        raise PosteriorStateError(
            f"Invalid numerical value: {name}"
        )

    try:
        number = float(value)

    except (ValueError, TypeError, OverflowError) as error:
        raise PosteriorStateError(
            f"Invalid numerical value: {name}"
        ) from error

    if not math.isfinite(number) or number < 0:
        raise PosteriorStateError(
            f"Invalid numerical value: {name}"
        )

    return number


def validate_positive_parameter(
    value: Any,
    name: str,
) -> float:
    """Validate a positive Beta parameter."""

    number = validate_nonnegative_number(
        value,
        name,
    )

    if number <= 0:
        raise PosteriorStateError(
            f"Posterior parameter must be positive: {name}"
        )

    return number


def validate_learnable_action(
    action: Any,
) -> str:
    """Require a supported learnable recovery action."""

    if (
        not isinstance(action, str)
        or action not in LEARNABLE_ACTIONS
    ):
        raise PosteriorStateError(
            "Unsupported learnable recovery action."
        )

    return action


def validate_context_key(
    context_key: Any,
) -> str:
    """Validate a canonical recovery context key."""

    if not isinstance(context_key, str):
        raise PosteriorStateError(
            "Context key must be a string."
        )

    try:
        values = json.loads(context_key)

    except (ValueError, TypeError) as error:
        raise PosteriorStateError(
            "Invalid context key."
        ) from error

    if (
        not isinstance(values, list)
        or len(values) != len(
            RECOVERY_CONTEXT_DIMENSIONS
        )
    ):
        raise PosteriorStateError(
            "Invalid context key dimensions."
        )

    context = dict(
        zip(
            RECOVERY_CONTEXT_DIMENSIONS,
            values,
        )
    )

    try:
        validate_context(context)

        canonical_key = generate_context_key(
            context
        )

    except (ValueError, TypeError, KeyError) as error:
        raise PosteriorStateError(
            "Invalid context key values."
        ) from error

    if canonical_key != context_key:
        raise PosteriorStateError(
            "Context key is not canonical."
        )

    return context_key


def validate_action_posterior(
    posterior: Mapping[str, Any],
) -> None:
    """Validate posterior parameters and counters."""

    if not isinstance(posterior, Mapping):
        raise PosteriorStateError(
            "Action posterior must be a mapping."
        )

    if set(posterior) != set(POSTERIOR_FIELDS):
        raise PosteriorStateError(
            "Invalid action posterior fields."
        )

    alpha = validate_positive_parameter(
        posterior["alpha"],
        "alpha",
    )

    beta_value = validate_positive_parameter(
        posterior["beta"],
        "beta",
    )

    observations = validate_nonnegative_integer(
        posterior["observations"],
        "observations",
    )

    successes = validate_nonnegative_integer(
        posterior["successes"],
        "successes",
    )

    failures = validate_nonnegative_integer(
        posterior["failures"],
        "failures",
    )

    if observations != successes + failures:
        raise PosteriorStateError(
            "Posterior observation count is inconsistent."
        )

    if alpha != PRIOR_ALPHA + successes:
        raise PosteriorStateError(
            "Alpha is inconsistent with successful outcomes."
        )

    if beta_value != PRIOR_BETA + failures:
        raise PosteriorStateError(
            "Beta is inconsistent with failed outcomes."
        )

    for field in (
        "total_cost",
        "total_recovered_amount",
        "total_recovery_time_minutes",
    ):
        validate_nonnegative_number(
            posterior[field],
            field,
        )

    if observations == 0:

        if any(
            posterior[field] != 0
            for field in (
                "total_cost",
                "total_recovered_amount",
                "total_recovery_time_minutes",
            )
        ):
            raise PosteriorStateError(
                "Unobserved posterior contains outcome totals."
            )

    if (
        successes == 0
        and posterior["total_recovered_amount"] != 0
    ):
        raise PosteriorStateError(
            "Recovered amount exists without successful outcomes."
        )


def validate_policy_state(
    policy_state: dict[str, Any],
    *,
    deep: bool = True,
) -> None:
    """Validate policy structure and learning counters."""

    if not isinstance(policy_state, dict):
        raise PosteriorStateError(
            "Policy state must be a dictionary."
        )

    if set(policy_state) != set(POLICY_STATE_FIELDS):
        raise PosteriorStateError(
            "Invalid policy state fields."
        )

    if (
        policy_state["policy_version"]
        != RECOVERY_POLICY_VERSION
    ):
        raise PosteriorStateError(
            "Incompatible recovery policy version."
        )

    for field in (
        "posteriors",
        "pending_decisions",
        "processed_feedback",
    ):
        if not isinstance(policy_state[field], dict):
            raise PosteriorStateError(
                f"Invalid policy collection: {field}"
            )

    for field in POLICY_COUNTER_FIELDS:

        validate_nonnegative_integer(
            policy_state[field],
            field,
        )

    for field in POLICY_FINANCIAL_FIELDS:

        validate_nonnegative_number(
            policy_state[field],
            field,
        )

    if (
        policy_state["total_feedback"]
        != policy_state["total_successes"]
        + policy_state["total_failures"]
    ):
        raise PosteriorStateError(
            "Policy outcome counters are inconsistent."
        )

    if (
        policy_state["total_learning_updates"]
        > policy_state["total_feedback"]
    ):
        raise PosteriorStateError(
            "Learning updates exceed processed feedback."
        )

    if (
        policy_state["total_feedback"]
        > policy_state["total_decisions"]
    ):
        raise PosteriorStateError(
            "Feedback count exceeds decision count."
        )

    if not deep:
        return

    pending_ids = set(
        policy_state["pending_decisions"]
    )

    processed_ids = set(
        policy_state["processed_feedback"]
    )

    if pending_ids & processed_ids:
        raise PosteriorStateError(
            "Decision exists in pending and processed states."
        )

    total_observations = 0

    total_successes = 0

    total_failures = 0

    total_cost = 0.0

    total_recovered_amount = 0.0

    total_recovery_time = 0.0

    for context_key, actions in (
        policy_state["posteriors"].items()
    ):
        validate_context_key(context_key)

        if not isinstance(actions, dict):
            raise PosteriorStateError(
                "Invalid context posterior collection."
            )

        for action, posterior in actions.items():

            validate_learnable_action(action)

            validate_action_posterior(posterior)

            total_observations += posterior[
                "observations"
            ]

            total_successes += posterior[
                "successes"
            ]

            total_failures += posterior[
                "failures"
            ]

            total_cost += posterior[
                "total_cost"
            ]

            total_recovered_amount += posterior[
                "total_recovered_amount"
            ]

            total_recovery_time += posterior[
                "total_recovery_time_minutes"
            ]

    # Validate every stored feedback record.
    for decision_id, record in policy_state["processed_feedback"].items():

        if not isinstance(record, Mapping):
            raise PosteriorStateError(
                "Invalid processed feedback record."
            )

        decision = record.get("decision")
        feedback = record.get("feedback")

        if (
            not isinstance(decision, Mapping)
            or not isinstance(feedback, Mapping)
        ):
            raise PosteriorStateError(
                "Invalid processed feedback payload."
            )

        permission = decision.get("learning_allowed")

        if type(permission) is not bool:
            raise PosteriorStateError(
                "Invalid stored learning permission."
            )

        if (
            not isinstance(decision_id, str)
            or not decision_id.strip()
            or decision.get("decision_id") != decision_id
            or feedback.get("decision_id") != decision_id
        ):
            raise PosteriorStateError(
                "Processed decision identifier mismatch."
            )

        required_fields = {
            "decision_id",
            "recovery_success",
            "recovered_amount",
            "recovery_cost",
            "recovery_time_minutes",
            "reward",
            "net_recovery_value",
        }

        if not required_fields.issubset(feedback):
            raise PosteriorStateError(
                "Missing stored feedback fields."
            )

        success = validate_nonnegative_integer(
            feedback["recovery_success"],
            "recovery_success",
        )

        if success not in (0, 1):
            raise PosteriorStateError(
                "Invalid stored recovery outcome."
            )

        reward = validate_nonnegative_integer(
            feedback["reward"],
            "reward",
        )

        if reward != success:
            raise PosteriorStateError(
                "Stored reward is inconsistent."
            )

        amount = validate_nonnegative_number(
            feedback["recovered_amount"],
            "recovered_amount",
        )

        original_amount = validate_positive_parameter(
            decision.get("amount"),
            "amount",
        )

        cost = validate_nonnegative_number(
            feedback["recovery_cost"],
            "recovery_cost",
        )

        duration = validate_nonnegative_number(
            feedback["recovery_time_minutes"],
            "recovery_time_minutes",
        )

        if amount > original_amount:
            raise PosteriorStateError(
                "Stored recovered amount exceeds payment amount."
            )

        if success == 0 and amount != 0:
            raise PosteriorStateError(
                "Failed recovery cannot recover money."
            )

        if success == 1 and amount <= 0:
            raise PosteriorStateError(
                "Successful recovery requires a positive amount."
            )

        net_value = feedback["net_recovery_value"]

        if (
            isinstance(net_value, (bool, np.bool_))
            or not isinstance(net_value, Real)
        ):
            raise PosteriorStateError(
                "Invalid stored net recovery value."
            )

        try:
            net_value = float(net_value)
        except (ValueError, TypeError, OverflowError) as error:
            raise PosteriorStateError(
                "Invalid stored net recovery value."
            ) from error

        if not math.isfinite(net_value):
            raise PosteriorStateError(
                "Stored net recovery value must be finite."
            )

        if not math.isclose(
            net_value,
            amount - cost,
            rel_tol=1e-9,
            abs_tol=1e-8,
        ):
            raise PosteriorStateError(
                "Stored net recovery value is inconsistent."
            )

        # Learned outcomes are already included in posteriors.
        if permission:
            continue

        # Include outcomes that did not update a posterior.
        total_successes += success
        total_failures += 1 - success
        total_cost += cost
        total_recovered_amount += amount
        total_recovery_time += duration

    if (
        total_observations
        != policy_state["total_learning_updates"]
        or total_successes
        != policy_state["total_successes"]
        or total_failures
        != policy_state["total_failures"]
    ):
        raise PosteriorStateError(
            "Aggregate recovery counters are inconsistent."
        )

    totals = {
        "total_recovery_cost": total_cost,
        "total_recovered_amount": total_recovered_amount,
        "total_recovery_time_minutes": total_recovery_time,
    }

    for field, expected in totals.items():

        if not math.isclose(
            policy_state[field],
            expected,
            rel_tol=1e-9,
            abs_tol=1e-8,
        ):
            raise PosteriorStateError(
                f"Aggregate policy total is inconsistent: {field}"
            )


def get_action_posterior(
    policy_state: dict[str, Any],
    context_key: str,
    action: str,
) -> dict[str, Any]:
    """Retrieve or initialize a context-action posterior."""

    validate_policy_state(
        policy_state,
        deep=False,
    )

    validate_context_key(context_key)

    validate_learnable_action(action)

    posteriors = policy_state["posteriors"]

    # Initialize a new context only after validation
    if context_key not in posteriors:

        posterior = create_action_posterior()

        posteriors[context_key] = {
            action: posterior,
        }

        return posterior

    actions = posteriors[context_key]

    if not isinstance(actions, dict):
        raise PosteriorStateError(
            "Invalid context posterior collection."
        )

    # Initialize an unseen recovery action
    if action not in actions:

        actions[action] = create_action_posterior()

    posterior = actions[action]

    if not isinstance(posterior, dict):
        raise PosteriorStateError(
            "Stored posterior must be a dictionary."
        )

    validate_action_posterior(posterior)

    return posterior


def calculate_posterior_statistics(
    posterior: Mapping[str, Any],
) -> dict[str, float]:
    """Calculate Beta posterior statistics."""

    if not isinstance(posterior, Mapping):
        raise PosteriorStateError(
            "Posterior must be a mapping."
        )

    if "alpha" not in posterior or "beta" not in posterior:
        raise PosteriorStateError(
            "Posterior parameters are missing."
        )

    alpha = validate_positive_parameter(
        posterior["alpha"],
        "alpha",
    )

    beta_value = validate_positive_parameter(
        posterior["beta"],
        "beta",
    )

    parameter_sum = alpha + beta_value

    if not math.isfinite(parameter_sum):
        raise PosteriorStateError(
            "Posterior parameter sum is not finite."
        )

    posterior_mean = (
        alpha / parameter_sum
    )

    # Numerically stable equivalent variance formula
    posterior_variance = (
        posterior_mean
        * (beta_value / parameter_sum)
        / (parameter_sum + 1)
    )

    lower_bound, upper_bound = (
        beta_distribution.ppf(
            [
                CREDIBLE_INTERVAL_LOWER,
                CREDIBLE_INTERVAL_UPPER,
            ],
            alpha,
            beta_value,
        )
    )

    statistics = {
        "posterior_mean": float(
            posterior_mean
        ),
        "posterior_variance": float(
            posterior_variance
        ),
        "credible_interval_lower": float(
            lower_bound
        ),
        "credible_interval_upper": float(
            upper_bound
        ),
    }

    if not all(
        math.isfinite(value)
        for value in statistics.values()
    ):
        raise PosteriorStateError(
            "Posterior statistics are not finite."
        )

    if not (
        0 <= statistics["posterior_mean"] <= 1
        and statistics["posterior_variance"] >= 0
        and 0
        <= statistics["credible_interval_lower"]
        <= statistics["credible_interval_upper"]
        <= 1
    ):
        raise PosteriorStateError(
            "Invalid calculated posterior statistics."
        )

    return statistics


def copy_policy_state(
    policy_state: dict[str, Any],
) -> dict[str, Any]:
    """Return an independent validated policy state."""

    validate_policy_state(
        policy_state,
        deep=True,
    )

    return deepcopy(policy_state)
