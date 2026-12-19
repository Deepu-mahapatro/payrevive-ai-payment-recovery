
"""Deterministic synthetic recovery outcome simulation."""

import hashlib
import math

from collections.abc import Mapping
from numbers import Integral, Real

from app.core.constants import FAILURE_CAUSES

from app.recovery.action_space import (
    RECOVERY_ACTIONS,
    FAILURE_CAUSE_ACTION_MAPPING,
)


SIMULATION_ACTIONS = (
    *RECOVERY_ACTIONS,
    "NO_ACTION",
)

OUTCOME_SOURCE = "SYNTHETIC_SIMULATION"

SIMULATION_ONLY = True

EXECUTION_AUTHORIZED = False

AUTOMATIC_PAYMENT_RETRY_ALLOWED = False


class OutcomeSimulationError(ValueError):
    """Represent invalid recovery simulation inputs."""


def validate_number(
    value,
    name,
    minimum=0,
    maximum=None,
):
    """Validate finite numeric values."""

    if isinstance(value, bool) or not isinstance(
        value, Real
    ):
        raise OutcomeSimulationError(
            f"{name} must be numeric."
        )

    value = float(value)

    if not math.isfinite(value):
        raise OutcomeSimulationError(
            f"{name} must be finite."
        )

    if value < minimum:
        raise OutcomeSimulationError(
            f"{name} must be at least {minimum}."
        )

    if maximum is not None and value > maximum:
        raise OutcomeSimulationError(
            f"{name} must not exceed {maximum}."
        )

    return value


def validate_seed(seed):
    """Validate the simulation seed."""

    if (
        isinstance(seed, bool)
        or not isinstance(seed, Integral)
        or seed < 0
    ):
        raise OutcomeSimulationError(
            "Seed must be a non-negative integer."
        )

    return int(seed)


def validate_action(action):
    """Validate the requested simulation action."""

    if action not in SIMULATION_ACTIONS:
        raise OutcomeSimulationError(
            f"Unsupported simulation action: {action}"
        )

    return action


def validate_context(context):
    """Validate recovery simulation context."""

    if not isinstance(context, Mapping):
        raise OutcomeSimulationError(
            "Context must be a mapping."
        )

    required_fields = {
        "predicted_cause",
        "amount",
        "bank_success_rate_1h",
        "customer_success_rate_30d",
        "attempt_number",
    }

    missing = required_fields - set(context)

    if missing:
        raise OutcomeSimulationError(
            f"Missing context fields: {sorted(missing)}"
        )

    cause = context["predicted_cause"]

    if cause not in FAILURE_CAUSES:
        raise OutcomeSimulationError(
            "Unsupported failure cause."
        )

    amount = validate_number(
        context["amount"],
        "amount",
    )

    if amount <= 0:
        raise OutcomeSimulationError(
            "Amount must be positive."
        )

    bank_rate = validate_number(
        context["bank_success_rate_1h"],
        "bank_success_rate_1h",
        maximum=1,
    )

    customer_rate = validate_number(
        context["customer_success_rate_30d"],
        "customer_success_rate_30d",
        maximum=1,
    )

    attempt = context["attempt_number"]

    if (
        isinstance(attempt, bool)
        or not isinstance(attempt, Integral)
        or attempt < 1
    ):
        raise OutcomeSimulationError(
            "Attempt number must be a positive integer."
        )

    return {
        "predicted_cause": cause,
        "amount": amount,
        "bank_success_rate_1h": bank_rate,
        "customer_success_rate_30d": customer_rate,
        "attempt_number": int(attempt),
    }


def validate_simulation_config(config):
    """Validate recovery simulation configuration."""

    if not isinstance(config, Mapping):
        raise OutcomeSimulationError(
            "Configuration must be a mapping."
        )

    probability_fields = (
        "natural_recovery_probability",
        "manual_review_probability",
        "default_compatible_probability",
    )

    required_fields = {
        *probability_fields,
        "probability_shift",
        "cost_multiplier",
        "duration_multiplier",
        "observation_horizon_minutes",
    }

    missing = required_fields - set(config)

    if missing:
        raise OutcomeSimulationError(
            f"Missing configuration fields: {sorted(missing)}"
        )

    normalized = {}

    for field in probability_fields:

        normalized[field] = validate_number(
            config[field],
            field,
            maximum=1,
        )

    normalized["probability_shift"] = validate_number(
        config["probability_shift"],
        "probability_shift",
        minimum=-1,
        maximum=1,
    )

    for field in (
        "cost_multiplier",
        "duration_multiplier",
        "observation_horizon_minutes",
    ):

        normalized[field] = validate_number(
            config[field],
            field,
        )

    if normalized["observation_horizon_minutes"] <= 0:
        raise OutcomeSimulationError(
            "Observation horizon must be positive."
        )

    if normalized["duration_multiplier"] <= 0:
        raise OutcomeSimulationError(
            "Duration multiplier must be positive."
        )

    return normalized


def validate_cause_probabilities(cause_probabilities):
    """Validate configured cause-action probabilities."""

    if not isinstance(cause_probabilities, Mapping):
        raise OutcomeSimulationError(
            "Cause probabilities must be a mapping."
        )

    if set(cause_probabilities) != set(FAILURE_CAUSES):
        raise OutcomeSimulationError(
            "Incomplete or unsupported failure causes."
        )

    for cause, probabilities in cause_probabilities.items():

        if not isinstance(probabilities, Mapping):
            raise OutcomeSimulationError(
                f"Invalid probabilities for {cause}"
            )

        for action, probability in probabilities.items():

            validate_action(action)

            validate_number(
                probability,
                f"{cause}/{action}",
                maximum=1,
            )


def validate_action_parameters(action_parameters):
    """Validate configured recovery costs and durations."""

    if not isinstance(action_parameters, Mapping):
        raise OutcomeSimulationError(
            "Action parameters must be a mapping."
        )

    for action in SIMULATION_ACTIONS:

        if action not in action_parameters:
            raise OutcomeSimulationError(
                f"Missing action parameters: {action}"
            )

        parameters = action_parameters[action]

        if not isinstance(parameters, Mapping):
            raise OutcomeSimulationError(
                f"Invalid action parameters: {action}"
            )

        for field in ("cost", "duration"):

            if field not in parameters:
                raise OutcomeSimulationError(
                    f"Missing {field} for {action}"
                )

            validate_number(
                parameters[field],
                f"{action}/{field}",
            )


def simulation_random_value(
    seed,
    episode_id,
    action,
    channel,
):
    """Generate deterministic random values using SHA-256."""

    seed = validate_seed(seed)

    validate_action(action)

    if (
        not isinstance(episode_id, str)
        or not episode_id.strip()
    ):
        raise OutcomeSimulationError(
            "Episode identifier must be a non-empty string."
        )

    if channel not in (
        "outcome",
        "cost",
        "duration",
    ):
        raise OutcomeSimulationError(
            "Unsupported random sampling channel."
        )

    payload = (
        f"{seed}|{episode_id}|{action}|{channel}"
    ).encode("utf-8")

    digest = hashlib.sha256(payload).digest()

    return int.from_bytes(
        digest[:8],
        byteorder="big",
    ) / (2 ** 64)


def calculate_simulated_recovery_probability(
    context,
    action,
    config,
    cause_probabilities,
):
    """Calculate context-aware synthetic recovery probability."""

    context = validate_context(context)

    action = validate_action(action)

    config = validate_simulation_config(config)

    validate_cause_probabilities(cause_probabilities)

    cause = context["predicted_cause"]

    bank_rate = context["bank_success_rate_1h"]

    customer_rate = context["customer_success_rate_30d"]

    attempt = context["attempt_number"]

    # Handle passive recovery actions.
    if action in ("NO_ACTION", "STOP_RETRY"):

        if cause == "PERMANENT_DECLINE":
            return 0.0

        probability = config[
            "natural_recovery_probability"
        ]

    elif action == "MANUAL_REVIEW":

        probability = config[
            "manual_review_probability"
        ]

    else:

        compatible_actions = (
            FAILURE_CAUSE_ACTION_MAPPING[cause]
        )

        if action not in compatible_actions:
            return 0.0

        probability = float(
            cause_probabilities[cause].get(
                action,
                config[
                    "default_compatible_probability"
                ],
            )
        )

    # Apply context adjustments.
    if action == "IMMEDIATE_RETRY":

        probability += 0.40 * (bank_rate - 0.5)

    elif action == "DELAYED_RETRY":

        probability += 0.15 * (0.5 - bank_rate)

    elif action == "NOTIFY_CUSTOMER":

        probability += 0.30 * (customer_rate - 0.5)

    elif action in (
        "REQUEST_REAUTHENTICATION",
        "REQUEST_CORRECTION",
    ):

        probability += 0.20 * (customer_rate - 0.5)

    if action in (
        "IMMEDIATE_RETRY",
        "DELAYED_RETRY",
    ):

        probability -= 0.05 * max(
            attempt - 1,
            0,
        )

    probability += config["probability_shift"]

    return float(
        min(0.95, max(0.01, probability))
    )


def validate_simulated_outcome(
    outcome,
    amount,
    observation_horizon,
):
    """Validate generated recovery outcome consistency."""

    if not isinstance(outcome, Mapping):
        raise OutcomeSimulationError(
            "Outcome must be a mapping."
        )

    amount = validate_number(amount, "amount")

    horizon = validate_number(
        observation_horizon,
        "observation_horizon",
    )

    required_fields = {
        "recovery_success",
        "recovered_amount",
        "recovery_cost",
        "recovery_time_minutes",
        "reward",
        "net_recovery_value",
        "simulated_probability",
        "outcome_source",
    }

    if set(outcome) != required_fields:
        raise OutcomeSimulationError(
            "Invalid outcome schema."
        )

    success = outcome["recovery_success"]

    reward = outcome["reward"]

    if (
        isinstance(success, bool)
        or not isinstance(success, Integral)
        or success not in (0, 1)
    ):
        raise OutcomeSimulationError(
            "Recovery success must be binary."
        )

    if (
        isinstance(reward, bool)
        or not isinstance(reward, Integral)
        or reward != success
    ):
        raise OutcomeSimulationError(
            "Reward must match recovery success."
        )

    recovered = validate_number(
        outcome["recovered_amount"],
        "recovered_amount",
        maximum=amount,
    )

    cost = validate_number(
        outcome["recovery_cost"],
        "recovery_cost",
    )

    duration = validate_number(
        outcome["recovery_time_minutes"],
        "recovery_time_minutes",
        maximum=horizon,
    )

    validate_number(
        outcome["simulated_probability"],
        "simulated_probability",
        maximum=1,
    )

    expected_amount = amount if success else 0.0

    if not math.isclose(
        recovered,
        expected_amount,
        abs_tol=1e-8,
    ):
        raise OutcomeSimulationError(
            "Recovered amount is inconsistent."
        )

    if not success and not math.isclose(
        duration,
        horizon,
        abs_tol=1e-8,
    ):
        raise OutcomeSimulationError(
            "Failed recovery must use observation horizon."
        )

    net_value = outcome["net_recovery_value"]

    if (
        isinstance(net_value, bool)
        or not isinstance(net_value, Real)
        or not math.isfinite(net_value)
        or not math.isclose(
            net_value,
            recovered - cost,
            abs_tol=1e-8,
        )
    ):
        raise OutcomeSimulationError(
            "Invalid net recovery value."
        )

    if outcome["outcome_source"] != OUTCOME_SOURCE:
        raise OutcomeSimulationError(
            "Invalid outcome source."
        )


def simulate_recovery_outcome(
    context,
    action,
    seed,
    episode_id,
    config,
    cause_probabilities,
    action_parameters,
):
    """Simulate recovery without executing real payments."""

    context = validate_context(context)

    action = validate_action(action)

    seed = validate_seed(seed)

    config = validate_simulation_config(config)

    validate_cause_probabilities(cause_probabilities)

    validate_action_parameters(action_parameters)

    probability = (
        calculate_simulated_recovery_probability(
            context=context,
            action=action,
            config=config,
            cause_probabilities=cause_probabilities,
        )
    )

    outcome_draw = simulation_random_value(
        seed,
        episode_id,
        action,
        "outcome",
    )

    cost_draw = simulation_random_value(
        seed,
        episode_id,
        action,
        "cost",
    )

    duration_draw = simulation_random_value(
        seed,
        episode_id,
        action,
        "duration",
    )

    parameters = action_parameters[action]

    horizon = config[
        "observation_horizon_minutes"
    ]

    success = int(
        outcome_draw < probability
    )

    cost = round(
        float(parameters["cost"])
        * (0.8 + 0.4 * cost_draw)
        * config["cost_multiplier"],
        2,
    )

    duration = round(
        float(parameters["duration"])
        * (0.75 + 0.5 * duration_draw)
        * config["duration_multiplier"],
        2,
    )

    if action in ("NO_ACTION", "STOP_RETRY"):

        duration = horizon * (
            0.25 + 0.75 * duration_draw
        )

    # Enforce the observation horizon.
    if duration > horizon:

        success = 0

    recovered_amount = (
        context["amount"] if success else 0.0
    )

    recovery_time = (
        min(round(duration, 2), horizon)
        if success
        else horizon
    )

    outcome = {
        "recovery_success": success,
        "recovered_amount": recovered_amount,
        "recovery_cost": cost,
        "recovery_time_minutes": recovery_time,
        "reward": success,
        "net_recovery_value": recovered_amount - cost,
        "simulated_probability": probability,
        "outcome_source": OUTCOME_SOURCE,
    }

    validate_simulated_outcome(
        outcome=outcome,
        amount=context["amount"],
        observation_horizon=horizon,
    )

    return outcome
