
"""Verify adaptive recovery learning and state isolation."""

from copy import deepcopy

import numpy as np
import pytest

from app.recovery.context_builder import build_context

from app.recovery.posterior_state import (
    create_policy_state,
    get_action_posterior,
    calculate_posterior_statistics,
    validate_policy_state,
)

from app.recovery.feedback import (
    register_decision,
    update_feedback,
)

from app.recovery.thompson_sampling import select_action


def apply_test_feedback(
    state,
    context_key,
    decision_id,
    action,
    success,
    learning_allowed=True,
    amount=1000.0,
    cost=5.0,
    duration=10.0,
):

    decision = {
        "decision_id": decision_id,
        "selected_action": action,
        "eligible_actions": [action],
        "context_key": context_key,
        "amount": amount,
        "learning_allowed": learning_allowed,
    }

    feedback = {
        "decision_id": decision_id,
        "recovery_success": int(success),
        "recovered_amount": amount if success else 0.0,
        "recovery_cost": cost,
        "recovery_time_minutes": duration,
    }

    register_decision(
        state,
        decision,
    )

    return update_feedback(
        state,
        feedback,
    )


@pytest.fixture
def context_key(payment_context):

    return build_context(
        payment_context
    )["context_key"]


@pytest.mark.unit
def test_success_increases_posterior_mean(
    policy_state,
    context_key,
):

    action = "NOTIFY_CUSTOMER"

    before = calculate_posterior_statistics(
        get_action_posterior(
            policy_state,
            context_key,
            action,
        )
    )["posterior_mean"]

    apply_test_feedback(
        policy_state,
        context_key,
        "SUCCESS-001",
        action,
        True,
    )

    after = calculate_posterior_statistics(
        get_action_posterior(
            policy_state,
            context_key,
            action,
        )
    )["posterior_mean"]

    assert before == 0.5

    assert after == pytest.approx(2 / 3)

    assert after > before


@pytest.mark.unit
def test_failure_decreases_posterior_mean(
    policy_state,
    context_key,
):

    action = "NOTIFY_CUSTOMER"

    apply_test_feedback(
        policy_state,
        context_key,
        "FAILURE-001",
        action,
        False,
    )

    posterior = get_action_posterior(
        policy_state,
        context_key,
        action,
    )

    statistics = calculate_posterior_statistics(
        posterior
    )

    assert statistics["posterior_mean"] == pytest.approx(
        1 / 3
    )

    assert statistics["posterior_mean"] < 0.5


@pytest.mark.regression
@pytest.mark.parametrize(
    "successes,failures",
    [
        (1, 0),
        (0, 1),
        (5, 5),
        (10, 2),
        (2, 10),
        (20, 0),
        (0, 20),
    ],
)
def test_multiple_learning_updates(
    policy_state,
    context_key,
    successes,
    failures,
):

    action = "NOTIFY_CUSTOMER"

    outcomes = (
        [True] * successes
        + [False] * failures
    )

    for index, success in enumerate(outcomes):

        apply_test_feedback(
            policy_state,
            context_key,
            f"LEARNING-{index}",
            action,
            success,
        )

    posterior = get_action_posterior(
        policy_state,
        context_key,
        action,
    )

    assert posterior["alpha"] == 1 + successes

    assert posterior["beta"] == 1 + failures

    assert posterior["observations"] == len(outcomes)

    assert posterior["successes"] == successes

    assert posterior["failures"] == failures

    assert policy_state["total_decisions"] == len(outcomes)

    assert policy_state["total_feedback"] == len(outcomes)

    assert policy_state["total_learning_updates"] == len(
        outcomes
    )

    assert policy_state["total_successes"] == successes

    assert policy_state["total_failures"] == failures

    assert policy_state["total_recovered_amount"] == (
        successes * 1000.0
    )

    assert policy_state["total_recovery_cost"] == (
        len(outcomes) * 5.0
    )

    validate_policy_state(policy_state)


@pytest.mark.regression
def test_mixed_learning_and_non_learning_feedback(
    policy_state,
    context_key,
):

    outcomes = [
        (True, True),
        (False, True),
        (True, False),
        (False, False),
        (True, True),
    ]

    for index, (success, learning) in enumerate(outcomes):

        apply_test_feedback(
            policy_state,
            context_key,
            f"MIXED-{index}",
            "NOTIFY_CUSTOMER",
            success,
            learning_allowed=learning,
        )

    assert policy_state["total_decisions"] == 5

    assert policy_state["total_feedback"] == 5

    assert policy_state["total_learning_updates"] == 3

    assert policy_state["total_successes"] == 3

    assert policy_state["total_failures"] == 2

    assert policy_state["total_recovery_cost"] == 25.0

    assert policy_state["total_recovered_amount"] == 3000.0

    assert policy_state["total_recovery_time_minutes"] == 50.0

    posterior = get_action_posterior(
        policy_state,
        context_key,
        "NOTIFY_CUSTOMER",
    )

    assert posterior["alpha"] == 3.0

    assert posterior["beta"] == 2.0

    assert posterior["observations"] == 3

    assert posterior["successes"] == 2

    assert posterior["failures"] == 1

    assert posterior["total_cost"] == 15.0

    assert posterior["total_recovered_amount"] == 2000.0

    assert posterior["total_recovery_time_minutes"] == 30.0

    statistics = calculate_posterior_statistics(
        posterior
    )

    assert statistics["posterior_mean"] == pytest.approx(
        0.60
    )

    validate_policy_state(policy_state)


@pytest.mark.unit
def test_action_learning_isolation(
    policy_state,
    context_key,
):

    apply_test_feedback(
        policy_state,
        context_key,
        "ACTION-001",
        "IMMEDIATE_RETRY",
        True,
    )

    learned = get_action_posterior(
        policy_state,
        context_key,
        "IMMEDIATE_RETRY",
    )

    independent = get_action_posterior(
        policy_state,
        context_key,
        "DELAYED_RETRY",
    )

    assert learned["alpha"] == 2.0

    assert independent["alpha"] == 1.0

    assert independent["beta"] == 1.0

    assert independent["observations"] == 0


@pytest.mark.unit
def test_context_learning_isolation(
    policy_state,
    payment_context,
):

    first_context = build_context(
        payment_context
    )["context_key"]

    second_payment = deepcopy(payment_context)

    second_payment["payment_method"] = "upi"

    second_context = build_context(
        second_payment
    )["context_key"]

    assert first_context != second_context

    apply_test_feedback(
        policy_state,
        first_context,
        "CONTEXT-001",
        "NOTIFY_CUSTOMER",
        True,
    )

    learned = get_action_posterior(
        policy_state,
        first_context,
        "NOTIFY_CUSTOMER",
    )

    independent = get_action_posterior(
        policy_state,
        second_context,
        "NOTIFY_CUSTOMER",
    )

    assert learned["alpha"] == 2.0

    assert independent["alpha"] == 1.0

    assert independent["observations"] == 0


@pytest.mark.unit
def test_independent_learning_sessions(
    context_key,
):

    first = create_policy_state()

    second = create_policy_state()

    apply_test_feedback(
        first,
        context_key,
        "SESSION-001",
        "NOTIFY_CUSTOMER",
        True,
    )

    assert first["total_learning_updates"] == 1

    assert second["total_learning_updates"] == 0

    assert second["posteriors"] == {}


@pytest.mark.regression
def test_learning_reproducibility(context_key):

    def run_learning():

        state = create_policy_state()

        for index, success in enumerate(
            [True, False, True, True, False]
        ):

            apply_test_feedback(
                state,
                context_key,
                f"REPRODUCIBLE-{index}",
                "NOTIFY_CUSTOMER",
                success,
            )

        return state

    first = run_learning()

    second = run_learning()

    assert first == second


@pytest.mark.integration
def test_learning_influences_action_selection(
    policy_state,
    context_key,
):

    for index in range(20):

        apply_test_feedback(
            policy_state,
            context_key,
            f"POSITIVE-{index}",
            "NOTIFY_CUSTOMER",
            True,
        )

        apply_test_feedback(
            policy_state,
            context_key,
            f"NEGATIVE-{index}",
            "IMMEDIATE_RETRY",
            False,
        )

    rng = np.random.default_rng(42)

    selections = {
        "NOTIFY_CUSTOMER": 0,
        "IMMEDIATE_RETRY": 0,
    }

    original = deepcopy(policy_state)

    for _ in range(100):

        result = select_action(
            context_key,
            list(selections),
            policy_state,
            rng,
        )

        selections[result["selected_action"]] += 1

        assert result[
            "automatic_payment_retry_allowed"
        ] is False

    assert selections["NOTIFY_CUSTOMER"] >= 90

    assert policy_state == original

    validate_policy_state(policy_state)


@pytest.mark.integration
def test_learning_then_selection(
    policy_state,
    context_key,
):

    apply_test_feedback(
        policy_state,
        context_key,
        "LEARN-SELECT-001",
        "NOTIFY_CUSTOMER",
        True,
    )

    result = select_action(
        context_key,
        [
            "IMMEDIATE_RETRY",
            "NOTIFY_CUSTOMER",
        ],
        policy_state,
        np.random.default_rng(42),
    )

    scores = {
        item["action"]: item
        for item in result["action_scores"]
    }

    assert scores["NOTIFY_CUSTOMER"][
        "posterior_mean"
    ] == pytest.approx(2 / 3)

    assert scores["IMMEDIATE_RETRY"][
        "posterior_mean"
    ] == 0.5

    assert policy_state["total_learning_updates"] == 1

    validate_policy_state(policy_state)
