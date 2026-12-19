
"""Safety-aware baseline recovery strategies."""

from collections.abc import Mapping

from app.core.constants import FAILURE_CAUSES

from app.recovery.action_space import (
    RECOVERY_ACTIONS,
    FAILURE_CAUSE_ACTION_MAPPING,
)


DO_NOTHING = "DO_NOTHING"
NAIVE_RETRY = "NAIVE_RETRY"
RULE_BASED = "RULE_BASED"

ENHANCED_THOMPSON_SAMPLING = (
    "ENHANCED_THOMPSON_SAMPLING"
)

NO_ACTION = "NO_ACTION"

BASELINE_STRATEGIES = (
    DO_NOTHING,
    NAIVE_RETRY,
    RULE_BASED,
)

BENCHMARK_STRATEGIES = (
    *BASELINE_STRATEGIES,
    ENHANCED_THOMPSON_SAMPLING,
)

NAIVE_RETRY_PREFERENCES = (
    "IMMEDIATE_RETRY",
    "DELAYED_RETRY",
    "STOP_RETRY",
    "MANUAL_REVIEW",
)

SIMULATION_ONLY = True

EXECUTION_AUTHORIZED = False

AUTOMATIC_PAYMENT_RETRY_ALLOWED = False


class BaselineStrategyError(ValueError):
    """Represent invalid baseline strategy inputs."""


def validate_strategy(strategy):
    """Validate the baseline strategy name."""

    if (
        not isinstance(strategy, str)
        or strategy not in BASELINE_STRATEGIES
    ):
        raise BaselineStrategyError(
            f"Unsupported baseline strategy: {strategy}"
        )

    return strategy


def validate_failure_cause(cause):
    """Validate a supported failure cause."""

    if (
        not isinstance(cause, str)
        or cause not in FAILURE_CAUSES
    ):
        raise BaselineStrategyError(
            f"Unsupported failure cause: {cause}"
        )

    return cause


def validate_eligible_actions(eligible_actions):
    """Validate actions supplied by the safety policy."""

    if not isinstance(
        eligible_actions,
        (list, tuple),
    ):
        raise BaselineStrategyError(
            "Eligible actions must be a list or tuple."
        )

    actions = []

    for action in eligible_actions:

        if (
            not isinstance(action, str)
            or action not in RECOVERY_ACTIONS
        ):
            raise BaselineStrategyError(
                f"Unsupported recovery action: {action}"
            )

        if action in actions:
            raise BaselineStrategyError(
                f"Duplicate eligible action: {action}"
            )

        actions.append(action)

    return tuple(actions)


def validate_rule_preferences(rule_preferences):
    """Validate configured rule-based action preferences."""

    if not isinstance(rule_preferences, Mapping):
        raise BaselineStrategyError(
            "Rule preferences must be a mapping."
        )

    if set(rule_preferences) != set(FAILURE_CAUSES):
        raise BaselineStrategyError(
            "Rule preferences must cover all failure causes."
        )

    normalized = {}

    for cause, preferences in rule_preferences.items():

        validate_failure_cause(cause)

        actions = validate_eligible_actions(
            preferences
        )

        if not actions:
            raise BaselineStrategyError(
                f"Empty rule preferences for {cause}"
            )

        # Preserve original notebook preferences.
        # Action compatibility is enforced during selection.

        normalized[cause] = actions

    return normalized


def select_do_nothing_action():
    """Return a passive recovery action."""

    return NO_ACTION


def select_naive_retry_action(eligible_actions):
    """Select the first eligible retry-first action."""

    eligible = validate_eligible_actions(
        eligible_actions
    )

    for action in NAIVE_RETRY_PREFERENCES:

        if action in eligible:

            return action

    return NO_ACTION


def select_rule_based_action(
    cause,
    eligible_actions,
    rule_preferences,
):
    """Select a safe action using predefined preferences."""

    cause = validate_failure_cause(cause)

    eligible = validate_action_compatibility(
        cause,
        eligible_actions,
    )

    preferences = validate_rule_preferences(
        rule_preferences
    )

    # Select only actions approved by the safety policy.

    for action in preferences[cause]:

        if action in eligible:

            return action

    for fallback in (
        "STOP_RETRY",
        "MANUAL_REVIEW",
    ):

        if fallback in eligible:

            return fallback

    return NO_ACTION


def validate_action_compatibility(
    cause,
    eligible_actions,
):
    """Reject incompatible learnable recovery actions."""

    cause = validate_failure_cause(cause)

    eligible = validate_eligible_actions(
        eligible_actions
    )

    compatible = (
        FAILURE_CAUSE_ACTION_MAPPING[cause]
    )

    for action in eligible:

        if action in (
            "MANUAL_REVIEW",
            "STOP_RETRY",
        ):
            continue

        if action not in compatible:
            raise BaselineStrategyError(
                f"Incompatible eligible action: "
                f"{cause}/{action}"
            )

    return eligible


def select_baseline_action(
    strategy,
    context,
    eligible_actions,
    rule_preferences=None,
):
    """Select a baseline action without adaptive learning."""

    strategy = validate_strategy(strategy)

    if not isinstance(context, Mapping):
        raise BaselineStrategyError(
            "Context must be a mapping."
        )

    if "predicted_cause" not in context:
        raise BaselineStrategyError(
            "Missing predicted failure cause."
        )

    cause = validate_failure_cause(
        context["predicted_cause"]
    )

    eligible = validate_action_compatibility(
        cause,
        eligible_actions,
    )

    if strategy == DO_NOTHING:

        selected_action = select_do_nothing_action()

    elif strategy == NAIVE_RETRY:

        selected_action = select_naive_retry_action(
            eligible
        )

    else:

        selected_action = select_rule_based_action(
            cause=cause,
            eligible_actions=eligible,
            rule_preferences=rule_preferences,
        )

    if (
        selected_action != NO_ACTION
        and selected_action not in eligible
    ):
        raise BaselineStrategyError(
            "Selected action is not eligible."
        )

    return {
        "strategy": strategy,
        "selected_action": selected_action,
        "eligible_actions": list(eligible),
        "learning_allowed": False,
        "feedback_expected": False,
        "simulation_only": SIMULATION_ONLY,
        "automatic_payment_retry_allowed": (
            AUTOMATIC_PAYMENT_RETRY_ALLOWED
        ),
        "execution_authorized": EXECUTION_AUTHORIZED,
    }
