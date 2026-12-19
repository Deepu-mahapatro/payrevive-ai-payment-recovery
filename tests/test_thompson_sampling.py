
"""Verify posterior state and Thompson Sampling selection."""

import math

from copy import deepcopy
from itertools import combinations

import numpy as np
import pytest

from app.recovery.action_space import (
    LEARNABLE_ACTIONS,
)

from app.recovery.context_builder import (
    build_context,
)

from app.recovery.posterior_state import (
    create_policy_state,
    create_action_posterior,
    get_action_posterior,
    calculate_posterior_statistics,
    validate_policy_state,
)

from app.recovery.thompson_sampling import (
    select_action,
)


@pytest.fixture
def context_key(payment_context):

    return build_context(
        payment_context
    )["context_key"]


@pytest.mark.unit
def test_initial_posterior():

    posterior = create_action_posterior()

    assert posterior["alpha"] == 1.0

    assert posterior["beta"] == 1.0

    assert posterior["observations"] == 0

    assert posterior["successes"] == 0

    assert posterior["failures"] == 0


@pytest.mark.unit
def test_initial_posterior_statistics():

    posterior = create_action_posterior()

    statistics = calculate_posterior_statistics(
        posterior
    )

    assert statistics["posterior_mean"] == 0.5

    assert statistics["posterior_variance"] == pytest.approx(
        1 / 12
    )

    assert statistics[
        "credible_interval_lower"
    ] == pytest.approx(0.025)

    assert statistics[
        "credible_interval_upper"
    ] == pytest.approx(0.975)


@pytest.mark.unit
def test_posterior_initialization(
    policy_state,
    context_key,
):

    posterior = get_action_posterior(
        policy_state,
        context_key,
        "IMMEDIATE_RETRY",
    )

    assert posterior["alpha"] == 1.0

    assert posterior["beta"] == 1.0

    validate_policy_state(policy_state)


@pytest.mark.unit
def test_posterior_identity(
    policy_state,
    context_key,
):

    first = get_action_posterior(
        policy_state,
        context_key,
        "IMMEDIATE_RETRY",
    )

    second = get_action_posterior(
        policy_state,
        context_key,
        "IMMEDIATE_RETRY",
    )

    assert first is second


@pytest.mark.unit
def test_independent_action_posteriors(
    policy_state,
    context_key,
):

    first = get_action_posterior(
        policy_state,
        context_key,
        "IMMEDIATE_RETRY",
    )

    second = get_action_posterior(
        policy_state,
        context_key,
        "DELAYED_RETRY",
    )

    assert first == second

    assert first is not second


@pytest.mark.unit
def test_independent_policy_states(
    context_key,
):

    first_state = create_policy_state()

    second_state = create_policy_state()

    first = get_action_posterior(
        first_state,
        context_key,
        "IMMEDIATE_RETRY",
    )

    second = get_action_posterior(
        second_state,
        context_key,
        "IMMEDIATE_RETRY",
    )

    assert first == second

    assert first is not second


@pytest.mark.unit
def test_valid_action_selection(
    context_key,
    eligible_actions,
    policy_state,
    random_generator,
):

    result = select_action(
        context_key,
        eligible_actions,
        policy_state,
        random_generator,
    )

    assert result["selected_action"] in eligible_actions

    assert result["context_key"] == context_key

    assert (
        result["selection_method"]
        == "CONTEXT_AWARE_ENHANCED_THOMPSON_SAMPLING"
    )

    assert result["automatic_payment_retry_allowed"] is False


@pytest.mark.regression
def test_reference_selection(
    context_key,
    eligible_actions,
    policy_state,
):

    result = select_action(
        context_key,
        eligible_actions,
        policy_state,
        np.random.default_rng(42),
    )

    assert result["selected_action"] == "NOTIFY_CUSTOMER"

    assert result["sampled_probability"] == pytest.approx(
        0.8968029669142108
    )

    assert result["posterior_mean"] == 0.5


@pytest.mark.regression
def test_reference_action_scores(
    context_key,
    eligible_actions,
    policy_state,
):

    result = select_action(
        context_key,
        eligible_actions,
        policy_state,
        np.random.default_rng(42),
    )

    scores = {
        item["action"]: item["sampled_probability"]
        for item in result["action_scores"]
    }

    assert scores["NOTIFY_CUSTOMER"] == pytest.approx(
        0.8968029669142108
    )

    assert scores["IMMEDIATE_RETRY"] == pytest.approx(
        0.6611679233762598
    )

    assert scores["DELAYED_RETRY"] == pytest.approx(
        0.22145847498048798
    )


@pytest.mark.unit
def test_sample_probability_range(
    context_key,
    eligible_actions,
    policy_state,
    random_generator,
):

    result = select_action(
        context_key,
        eligible_actions,
        policy_state,
        random_generator,
    )

    for score in result["action_scores"]:

        probability = score["sampled_probability"]

        assert math.isfinite(probability)

        assert 0 <= probability <= 1

        assert 0 <= score["posterior_mean"] <= 1


@pytest.mark.unit
def test_highest_sample_selected(
    context_key,
    eligible_actions,
    policy_state,
    random_generator,
):

    result = select_action(
        context_key,
        eligible_actions,
        policy_state,
        random_generator,
    )

    expected = sorted(
        result["action_scores"],
        key=lambda item: (
            -item["sampled_probability"],
            item["action"],
        ),
    )[0]

    assert result["selected_action"] == expected["action"]


@pytest.mark.unit
@pytest.mark.parametrize(
    "action",
    LEARNABLE_ACTIONS,
)
def test_single_eligible_action(
    context_key,
    policy_state,
    random_generator,
    action,
):

    result = select_action(
        context_key,
        [action],
        policy_state,
        random_generator,
    )

    assert result["selected_action"] == action

    assert len(result["action_scores"]) == 1


@pytest.mark.unit
def test_selection_reproducibility(
    context_key,
    eligible_actions,
):

    first = select_action(
        context_key,
        eligible_actions,
        create_policy_state(),
        np.random.default_rng(42),
    )

    second = select_action(
        context_key,
        eligible_actions,
        create_policy_state(),
        np.random.default_rng(42),
    )

    assert first == second


@pytest.mark.unit
def test_action_order_independence(
    context_key,
    eligible_actions,
):

    first = select_action(
        context_key,
        eligible_actions,
        create_policy_state(),
        np.random.default_rng(42),
    )

    second = select_action(
        context_key,
        list(reversed(eligible_actions)),
        create_policy_state(),
        np.random.default_rng(42),
    )

    assert first == second


@pytest.mark.safety
def test_selection_does_not_register_feedback(
    context_key,
    eligible_actions,
    policy_state,
    random_generator,
):

    select_action(
        context_key,
        eligible_actions,
        policy_state,
        random_generator,
    )

    assert policy_state["total_decisions"] == 0

    assert policy_state["total_feedback"] == 0

    assert policy_state["total_learning_updates"] == 0

    assert policy_state["pending_decisions"] == {}

    assert policy_state["processed_feedback"] == {}

    validate_policy_state(policy_state)


@pytest.mark.unit
def test_eligible_actions_not_modified(
    context_key,
    eligible_actions,
    policy_state,
    random_generator,
):

    original = deepcopy(eligible_actions)

    select_action(
        context_key,
        eligible_actions,
        policy_state,
        random_generator,
    )

    assert eligible_actions == original


ACTION_SUBSETS = [
    subset

    for size in range(
        1,
        len(LEARNABLE_ACTIONS) + 1,
    )

    for subset in combinations(
        LEARNABLE_ACTIONS,
        size,
    )
]


@pytest.mark.regression
@pytest.mark.parametrize(
    "actions",
    ACTION_SUBSETS,
)
@pytest.mark.parametrize(
    "seed",
    [42, 43, 44],
)
def test_all_action_subsets(
    context_key,
    actions,
    seed,
):

    state = create_policy_state()

    result = select_action(
        context_key,
        list(actions),
        state,
        np.random.default_rng(seed),
    )

    assert result["selected_action"] in actions

    assert set(
        result["eligible_actions"]
    ) == set(actions)

    assert len(
        result["action_scores"]
    ) == len(actions)

    assert {
        item["action"]
        for item in result["action_scores"]
    } == set(actions)

    assert result["automatic_payment_retry_allowed"] is False

    assert state["total_learning_updates"] == 0

    validate_policy_state(state)


@pytest.mark.safety
@pytest.mark.parametrize(
    "actions",
    [
        [],
        ["UNKNOWN_ACTION"],
        ["MANUAL_REVIEW"],
        ["STOP_RETRY"],
    ],
)
def test_invalid_action_selection(
    context_key,
    actions,
    policy_state,
    random_generator,
):

    original = deepcopy(policy_state)

    with pytest.raises(ValueError):

        select_action(
            context_key,
            actions,
            policy_state,
            random_generator,
        )

    assert policy_state == original
