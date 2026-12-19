
"""Validated recovery feedback and posterior learning."""

import json
import math

from copy import deepcopy
from numbers import Real
from typing import Any

import numpy as np

from app.recovery.action_space import (
    RECOVERY_ACTIONS,
    LEARNABLE_ACTIONS,
)

from app.recovery.posterior_state import (
    get_action_posterior,
    validate_policy_state,
)

from app.recovery.thompson_sampling import (
    validate_context_key,
)


REQUIRED_DECISION_FIELDS = (
    "decision_id",
    "selected_action",
    "eligible_actions",
    "context_key",
    "amount",
    "learning_allowed",
)

REQUIRED_FEEDBACK_FIELDS = (
    "decision_id",
    "recovery_success",
    "recovered_amount",
    "recovery_cost",
    "recovery_time_minutes",
)


def validate_required_fields(
    payload: dict,
    required_fields: tuple,
    payload_name: str,
) -> None:
    """Validate required payload fields."""

    if not isinstance(payload, dict):

        raise ValueError(
            f"{payload_name} must be a dictionary."
        )

    missing_fields = [
        field
        for field in required_fields
        if field not in payload
    ]

    if missing_fields:

        raise ValueError(
            f"Missing {payload_name.lower()} fields: "
            f"{missing_fields}"
        )


def validate_decision_id(
    decision_id: Any,
) -> str:
    """Validate a recovery decision identifier."""

    if (
        not isinstance(decision_id, str)
        or not decision_id.strip()
    ):

        raise ValueError(
            "Invalid decision identifier."
        )

    return decision_id


def validate_feedback_number(
    value: Any,
    name: str,
) -> float:
    """Validate finite nonnegative numeric values."""

    if (
        not isinstance(value, Real)
        or isinstance(value, (bool, np.bool_))
    ):

        raise ValueError(
            f"{name} must be numeric."
        )

    number = float(value)

    if (
        not math.isfinite(number)
        or number < 0
    ):

        raise ValueError(
            f"{name} must be finite and nonnegative."
        )

    return number


def validate_decision(
    decision: dict[str, Any],
) -> dict[str, Any]:
    """Validate and normalize a recovery decision."""

    validate_required_fields(
        decision,
        REQUIRED_DECISION_FIELDS,
        "Decision",
    )

    decision_id = validate_decision_id(
        decision["decision_id"]
    )

    selected_action = decision[
        "selected_action"
    ]

    if (
        not isinstance(selected_action, str)
        or selected_action not in RECOVERY_ACTIONS
    ):

        raise ValueError(
            "Unsupported recovery action."
        )

    eligible_actions = decision[
        "eligible_actions"
    ]

    if not isinstance(
        eligible_actions,
        (list, tuple, set),
    ):

        raise ValueError(
            "Invalid eligible action collection."
        )

    for action in eligible_actions:

        if (
            not isinstance(action, str)
            or action not in RECOVERY_ACTIONS
        ):

            raise ValueError(
                "Unsupported eligible recovery action."
            )

    if selected_action not in eligible_actions:

        raise ValueError(
            "Selected action is not eligible."
        )

    amount = validate_feedback_number(
        decision["amount"],
        "Payment amount",
    )

    if amount <= 0:

        raise ValueError(
            "Payment amount must be positive."
        )

    learning_allowed = decision[
        "learning_allowed"
    ]

    if not isinstance(
        learning_allowed,
        (bool, np.bool_),
    ):

        raise ValueError(
            "Invalid learning permission."
        )

    learning_allowed = bool(
        learning_allowed
    )

    context_key = decision[
        "context_key"
    ]

    if learning_allowed:

        if selected_action not in LEARNABLE_ACTIONS:

            raise ValueError(
                "Selected action is not learnable."
            )

        validate_context_key(context_key)

    elif context_key is not None:

        validate_context_key(context_key)

    normalized_decision = deepcopy(
        decision
    )

    normalized_decision.update({
        "decision_id": decision_id,
        "selected_action": selected_action,
        "eligible_actions": sorted(
            set(eligible_actions)
        ),
        "context_key": context_key,
        "amount": amount,
        "learning_allowed": learning_allowed,
    })

    # Require a serializable decision record.
    json.dumps(
        normalized_decision,
        allow_nan=False,
    )

    return normalized_decision


def register_decision(
    policy_state: dict[str, Any],
    decision: dict[str, Any],
) -> dict[str, Any]:
    """Register a unique pending recovery decision."""

    validate_policy_state(policy_state)

    normalized_decision = validate_decision(
        decision
    )

    decision_id = normalized_decision[
        "decision_id"
    ]

    if (
        decision_id in policy_state["pending_decisions"]
        or decision_id in policy_state["processed_feedback"]
    ):

        raise ValueError(
            f"Duplicate recovery decision: {decision_id}"
        )

    updated_state = deepcopy(
        policy_state
    )

    updated_state["pending_decisions"][
        decision_id
    ] = normalized_decision

    # Count each registered decision exactly once.
    updated_state["total_decisions"] += 1

    validate_policy_state(
        updated_state
    )

    response = {
        "decision_id": decision_id,
        "status": "REGISTERED",
        "selected_action": normalized_decision[
            "selected_action"
        ],
        "learning_allowed": normalized_decision[
            "learning_allowed"
        ],
    }

    json.dumps(
        response,
        allow_nan=False,
    )

    policy_state.clear()

    policy_state.update(
        updated_state
    )

    return response


def calculate_reward(
    recovery_success: Any,
) -> int:
    """Normalize a binary recovery outcome."""

    if not isinstance(
        recovery_success,
        (bool, int, np.bool_, np.integer),
    ):

        raise ValueError(
            "Recovery outcome must be binary."
        )

    reward = int(
        recovery_success
    )

    if reward not in (0, 1):

        raise ValueError(
            "Recovery outcome must be binary."
        )

    return reward


def validate_feedback(
    feedback: dict[str, Any],
    decision: dict[str, Any],
) -> dict[str, Any]:
    """Validate and normalize recovery feedback."""

    validate_required_fields(
        feedback,
        REQUIRED_FEEDBACK_FIELDS,
        "Feedback",
    )

    if not isinstance(decision, dict):

        raise ValueError(
            "Decision must be a dictionary."
        )

    decision_id = validate_decision_id(
        feedback["decision_id"]
    )

    if decision_id != decision.get(
        "decision_id"
    ):

        raise ValueError(
            "Feedback decision identifier mismatch."
        )

    success = calculate_reward(
        feedback["recovery_success"]
    )

    recovered_amount = validate_feedback_number(
        feedback["recovered_amount"],
        "Recovered amount",
    )

    recovery_cost = validate_feedback_number(
        feedback["recovery_cost"],
        "Recovery cost",
    )

    recovery_time = validate_feedback_number(
        feedback["recovery_time_minutes"],
        "Recovery time",
    )

    original_amount = validate_feedback_number(
        decision.get("amount"),
        "Payment amount",
    )

    if original_amount <= 0:

        raise ValueError(
            "Payment amount must be positive."
        )

    if recovered_amount > original_amount:

        raise ValueError(
            "Recovered amount exceeds original payment."
        )

    if success == 0 and recovered_amount != 0:

        raise ValueError(
            "Unsuccessful recovery cannot recover money."
        )

    if success == 1 and recovered_amount <= 0:

        raise ValueError(
            "Successful recovery requires a positive amount."
        )

    return {
        "decision_id": decision_id,
        "recovery_success": success,
        "recovered_amount": recovered_amount,
        "recovery_cost": recovery_cost,
        "recovery_time_minutes": recovery_time,
        "reward": success,
        "net_recovery_value": (
            recovered_amount - recovery_cost
        ),
    }


def check_duplicate_feedback(
    policy_state: dict[str, Any],
    feedback: dict[str, Any],
) -> dict[str, Any] | None:
    """Detect identical or conflicting feedback."""

    decision_id = validate_decision_id(
        feedback.get("decision_id")
    )

    previous_record = policy_state[
        "processed_feedback"
    ].get(decision_id)

    if previous_record is None:

        return None

    normalized_feedback = validate_feedback(
        feedback,
        previous_record["decision"],
    )

    if normalized_feedback != previous_record["feedback"]:

        raise ValueError(
            "Conflicting feedback for completed decision."
        )

    return {
        "decision_id": decision_id,
        "status": "DUPLICATE_IGNORED",
        "posterior_updated": False,
    }


def update_action_posterior(
    policy_state: dict[str, Any],
    decision: dict[str, Any],
    feedback: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Update the selected context-action posterior."""

    selected_action = decision[
        "selected_action"
    ]

    context_key = decision[
        "context_key"
    ]

    if decision["learning_allowed"] is not True:

        raise ValueError(
            "Learning permission is required."
        )

    if selected_action not in LEARNABLE_ACTIONS:

        raise ValueError(
            "Decision action is not learnable."
        )

    if selected_action not in decision["eligible_actions"]:

        raise ValueError(
            "Decision action was not eligible."
        )

    validate_context_key(
        context_key
    )

    posterior = get_action_posterior(
        policy_state,
        context_key,
        selected_action,
    )

    posterior_before = deepcopy(
        posterior
    )

    success = feedback[
        "recovery_success"
    ]

    if success == 1:

        posterior["alpha"] += 1

        posterior["successes"] += 1

    else:

        posterior["beta"] += 1

        posterior["failures"] += 1

    posterior["observations"] += 1

    posterior["total_cost"] += feedback[
        "recovery_cost"
    ]

    posterior["total_recovered_amount"] += feedback[
        "recovered_amount"
    ]

    posterior["total_recovery_time_minutes"] += feedback[
        "recovery_time_minutes"
    ]

    policy_state["total_learning_updates"] += 1

    posterior_after = deepcopy(
        posterior
    )

    return (
        posterior_before,
        posterior_after,
    )


def update_policy_statistics(
    policy_state: dict[str, Any],
    feedback: dict[str, Any],
) -> None:
    """Update aggregate recovery statistics."""

    policy_state["total_feedback"] += 1

    if feedback["recovery_success"] == 1:

        policy_state["total_successes"] += 1

    else:

        policy_state["total_failures"] += 1

    policy_state["total_recovery_cost"] += feedback[
        "recovery_cost"
    ]

    policy_state["total_recovered_amount"] += feedback[
        "recovered_amount"
    ]

    policy_state["total_recovery_time_minutes"] += feedback[
        "recovery_time_minutes"
    ]


def build_feedback_response(
    decision: dict[str, Any],
    feedback: dict[str, Any],
    posterior_updated: bool,
    posterior_before: dict[str, Any] | None,
    posterior_after: dict[str, Any] | None,
) -> dict[str, Any]:
    """Build the standardized feedback response."""

    return {
        "decision_id": feedback["decision_id"],
        "status": "PROCESSED",
        "selected_action": decision["selected_action"],
        "recovery_success": feedback["recovery_success"],
        "reward": feedback["reward"],
        "recovered_amount": feedback["recovered_amount"],
        "recovery_cost": feedback["recovery_cost"],
        "recovery_time_minutes": feedback[
            "recovery_time_minutes"
        ],
        "net_recovery_value": feedback[
            "net_recovery_value"
        ],
        "posterior_updated": posterior_updated,
        "posterior_before": deepcopy(posterior_before),
        "posterior_after": deepcopy(posterior_after),
    }


def update_feedback(
    policy_state: dict[str, Any],
    feedback: dict[str, Any],
) -> dict[str, Any]:
    """Process recovery feedback with protected state updates."""

    validate_policy_state(
        policy_state
    )

    validate_required_fields(
        feedback,
        REQUIRED_FEEDBACK_FIELDS,
        "Feedback",
    )

    decision_id = validate_decision_id(
        feedback["decision_id"]
    )

    duplicate_response = check_duplicate_feedback(
        policy_state,
        feedback,
    )

    if duplicate_response is not None:

        return duplicate_response

    if decision_id not in policy_state["pending_decisions"]:

        raise ValueError(
            "Unknown recovery decision."
        )

    decision = validate_decision(
        policy_state["pending_decisions"][
            decision_id
        ]
    )

    normalized_feedback = validate_feedback(
        feedback,
        decision,
    )

    # Apply changes to temporary state first.
    updated_state = deepcopy(
        policy_state
    )

    posterior_updated = False

    posterior_before = None

    posterior_after = None

    if decision["learning_allowed"] is True:

        (
            posterior_before,
            posterior_after,
        ) = update_action_posterior(
            updated_state,
            decision,
            normalized_feedback,
        )

        posterior_updated = True

    update_policy_statistics(
        updated_state,
        normalized_feedback,
    )

    updated_state["processed_feedback"][
        decision_id
    ] = {
        "decision": deepcopy(decision),
        "feedback": deepcopy(normalized_feedback),
    }

    del updated_state["pending_decisions"][
        decision_id
    ]

    response = build_feedback_response(
        decision=decision,
        feedback=normalized_feedback,
        posterior_updated=posterior_updated,
        posterior_before=posterior_before,
        posterior_after=posterior_after,
    )

    # Validate the completed state before committing.
    validate_policy_state(
        updated_state
    )

    json.dumps(
        response,
        allow_nan=False,
    )

    policy_state.clear()

    policy_state.update(
        updated_state
    )

    return response
