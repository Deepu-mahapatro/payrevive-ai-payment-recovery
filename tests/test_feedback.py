
"""Verify feedback registration, validation and idempotency."""

from copy import deepcopy

import pytest

from app.recovery.context_builder import build_context

from app.recovery.posterior_state import (
    validate_policy_state,
    get_action_posterior,
)

from app.recovery.feedback import (
    register_decision,
    validate_feedback,
    update_feedback,
)


@pytest.fixture
def recovery_decision(payment_context):

    return {
        "decision_id": "TEST-DECISION-001",
        "selected_action": "NOTIFY_CUSTOMER",
        "eligible_actions": [
            "IMMEDIATE_RETRY",
            "DELAYED_RETRY",
            "NOTIFY_CUSTOMER",
        ],
        "context_key": build_context(
            payment_context
        )["context_key"],
        "amount": 1000.0,
        "learning_allowed": True,
    }


@pytest.fixture
def registered_state(
    policy_state,
    recovery_decision,
):

    register_decision(
        policy_state,
        recovery_decision,
    )

    return policy_state


@pytest.mark.unit
def test_decision_registration(
    registered_state,
    recovery_decision,
):

    decision_id = recovery_decision["decision_id"]

    assert decision_id in registered_state[
        "pending_decisions"
    ]

    assert registered_state["total_decisions"] == 1

    assert registered_state["total_feedback"] == 0

    validate_policy_state(registered_state)


@pytest.mark.unit
def test_registration_input_integrity(
    policy_state,
    recovery_decision,
):

    original = deepcopy(recovery_decision)

    register_decision(
        policy_state,
        recovery_decision,
    )

    assert recovery_decision == original


@pytest.mark.unit
def test_successful_feedback_validation(
    recovery_decision,
    successful_feedback,
):

    feedback = validate_feedback(
        successful_feedback,
        recovery_decision,
    )

    assert feedback["recovery_success"] == 1

    assert feedback["reward"] == 1

    assert feedback["recovered_amount"] == 1000.0

    assert feedback["net_recovery_value"] == 998.0


@pytest.mark.unit
def test_successful_feedback_update(
    registered_state,
    successful_feedback,
    recovery_decision,
):

    result = update_feedback(
        registered_state,
        successful_feedback,
    )

    assert result["status"] == "PROCESSED"

    assert result["posterior_updated"] is True

    posterior = get_action_posterior(
        registered_state,
        recovery_decision["context_key"],
        recovery_decision["selected_action"],
    )

    assert posterior["alpha"] == 2.0

    assert posterior["beta"] == 1.0

    assert posterior["observations"] == 1

    assert posterior["successes"] == 1

    assert posterior["failures"] == 0

    assert registered_state["total_feedback"] == 1

    assert registered_state["total_learning_updates"] == 1

    assert registered_state["total_successes"] == 1

    validate_policy_state(registered_state)


@pytest.mark.unit
def test_failed_feedback_update(
    registered_state,
    failed_feedback,
    recovery_decision,
):

    failed_feedback["decision_id"] = recovery_decision[
        "decision_id"
    ]

    result = update_feedback(
        registered_state,
        failed_feedback,
    )

    assert result["status"] == "PROCESSED"

    assert result["posterior_updated"] is True

    posterior = get_action_posterior(
        registered_state,
        recovery_decision["context_key"],
        recovery_decision["selected_action"],
    )

    assert posterior["alpha"] == 1.0

    assert posterior["beta"] == 2.0

    assert posterior["observations"] == 1

    assert posterior["successes"] == 0

    assert posterior["failures"] == 1

    assert registered_state["total_failures"] == 1

    validate_policy_state(registered_state)


@pytest.mark.unit
def test_processed_feedback_storage(
    registered_state,
    successful_feedback,
):

    update_feedback(
        registered_state,
        successful_feedback,
    )

    decision_id = successful_feedback["decision_id"]

    assert decision_id not in registered_state[
        "pending_decisions"
    ]

    assert decision_id in registered_state[
        "processed_feedback"
    ]

    stored = registered_state[
        "processed_feedback"
    ][decision_id]

    assert "decision" in stored

    assert "feedback" in stored

    assert stored["feedback"]["reward"] == 1

    assert stored["feedback"]["net_recovery_value"] == 998.0


@pytest.mark.unit
def test_duplicate_feedback_ignored(
    registered_state,
    successful_feedback,
):

    update_feedback(
        registered_state,
        successful_feedback,
    )

    original = deepcopy(registered_state)

    result = update_feedback(
        registered_state,
        successful_feedback,
    )

    assert result["status"] == "DUPLICATE_IGNORED"

    assert result["posterior_updated"] is False

    assert registered_state == original


@pytest.mark.safety
def test_conflicting_duplicate_feedback(
    registered_state,
    successful_feedback,
):

    update_feedback(
        registered_state,
        successful_feedback,
    )

    original = deepcopy(registered_state)

    conflicting = deepcopy(successful_feedback)

    conflicting["recovery_cost"] = 100.0

    with pytest.raises(ValueError):

        update_feedback(
            registered_state,
            conflicting,
        )

    assert registered_state == original


@pytest.mark.safety
def test_unknown_decision_feedback(
    policy_state,
    successful_feedback,
):

    original = deepcopy(policy_state)

    with pytest.raises(ValueError):

        update_feedback(
            policy_state,
            successful_feedback,
        )

    assert policy_state == original


@pytest.mark.safety
@pytest.mark.parametrize(
    "field,value",
    [
        ("recovery_success", -1),
        ("recovery_success", 2),
        ("recovery_success", "success"),
        ("recovered_amount", -100.0),
        ("recovered_amount", 2000.0),
        ("recovered_amount", float("nan")),
        ("recovered_amount", float("inf")),
        ("recovery_cost", -1.0),
        ("recovery_cost", float("nan")),
        ("recovery_cost", float("inf")),
        ("recovery_time_minutes", -1.0),
        ("recovery_time_minutes", float("nan")),
        ("recovery_time_minutes", float("inf")),
    ],
)
def test_invalid_feedback_atomicity(
    registered_state,
    successful_feedback,
    field,
    value,
):

    successful_feedback[field] = value

    original = deepcopy(registered_state)

    with pytest.raises(ValueError):

        update_feedback(
            registered_state,
            successful_feedback,
        )

    assert registered_state == original


@pytest.mark.safety
@pytest.mark.parametrize(
    "field",
    [
        "decision_id",
        "recovery_success",
        "recovered_amount",
        "recovery_cost",
        "recovery_time_minutes",
    ],
)
def test_missing_feedback_fields(
    registered_state,
    successful_feedback,
    field,
):

    successful_feedback.pop(field)

    original = deepcopy(registered_state)

    with pytest.raises(ValueError):

        update_feedback(
            registered_state,
            successful_feedback,
        )

    assert registered_state == original


@pytest.mark.safety
def test_failed_recovery_with_positive_amount(
    registered_state,
    successful_feedback,
):

    successful_feedback["recovery_success"] = 0

    original = deepcopy(registered_state)

    with pytest.raises(ValueError):

        update_feedback(
            registered_state,
            successful_feedback,
        )

    assert registered_state == original


@pytest.mark.unit
def test_feedback_input_integrity(
    registered_state,
    successful_feedback,
):

    original = deepcopy(successful_feedback)

    update_feedback(
        registered_state,
        successful_feedback,
    )

    assert successful_feedback == original


@pytest.mark.unit
def test_financial_statistics(
    registered_state,
    successful_feedback,
    recovery_decision,
):

    update_feedback(
        registered_state,
        successful_feedback,
    )

    assert registered_state["total_recovery_cost"] == 2.0

    assert registered_state["total_recovered_amount"] == 1000.0

    assert registered_state[
        "total_recovery_time_minutes"
    ] == 10.0

    posterior = get_action_posterior(
        registered_state,
        recovery_decision["context_key"],
        recovery_decision["selected_action"],
    )

    assert posterior["total_cost"] == 2.0

    assert posterior["total_recovered_amount"] == 1000.0

    assert posterior["total_recovery_time_minutes"] == 10.0


@pytest.mark.safety
def test_learning_disabled_feedback(
    policy_state,
    recovery_decision,
    successful_feedback,
):

    recovery_decision["learning_allowed"] = False

    register_decision(
        policy_state,
        recovery_decision,
    )

    original_posteriors = deepcopy(
        policy_state["posteriors"]
    )

    result = update_feedback(
        policy_state,
        successful_feedback,
    )

    assert result["status"] == "PROCESSED"

    assert result["posterior_updated"] is False

    assert result["posterior_before"] is None

    assert result["posterior_after"] is None

    assert policy_state["posteriors"] == original_posteriors

    assert policy_state["total_feedback"] == 1

    assert policy_state["total_learning_updates"] == 0

    assert policy_state["total_successes"] == 1

    validate_policy_state(policy_state)


@pytest.mark.safety
@pytest.mark.parametrize(
    "field,value",
    [
        ("reward", 0),
        ("recovery_success", 2),
        ("recovered_amount", -100),
        ("recovery_cost", -1),
        ("recovery_time_minutes", -1),
        ("net_recovery_value", -999),
    ],
)
def test_corrupted_stored_feedback(
    registered_state,
    successful_feedback,
    field,
    value,
):

    update_feedback(
        registered_state,
        successful_feedback,
    )

    corrupted = deepcopy(registered_state)

    decision_id = successful_feedback["decision_id"]

    corrupted["processed_feedback"][
        decision_id
    ]["feedback"][field] = value

    with pytest.raises(ValueError):

        validate_policy_state(corrupted)
