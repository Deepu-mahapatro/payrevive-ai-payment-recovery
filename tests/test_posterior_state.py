
"""Verify recovery posterior state and statistical calculations."""

import json

from copy import deepcopy
from itertools import product

import pytest

from app.core.constants import FAILURE_CAUSES

from app.recovery.action_space import LEARNABLE_ACTIONS

from app.recovery.posterior_state import (
    create_policy_state,
    create_action_posterior,
    get_action_posterior,
    calculate_posterior_statistics,
    validate_policy_state,
    copy_policy_state,
)


EXPECTED_STATE_FIELDS = {
    "policy_version",
    "posteriors",
    "pending_decisions",
    "processed_feedback",
    "total_decisions",
    "total_feedback",
    "total_learning_updates",
    "total_successes",
    "total_failures",
    "total_recovery_cost",
    "total_recovered_amount",
    "total_recovery_time_minutes",
}


EXPECTED_POSTERIOR_FIELDS = {
    "alpha",
    "beta",
    "observations",
    "successes",
    "failures",
    "total_cost",
    "total_recovered_amount",
    "total_recovery_time_minutes",
}


@pytest.mark.unit
def test_policy_state_schema():

    state = create_policy_state()

    assert set(state) == EXPECTED_STATE_FIELDS

    validate_policy_state(state)


@pytest.mark.unit
def test_policy_version():

    state = create_policy_state()

    assert state["policy_version"] == "1.0.0"


@pytest.mark.unit
def test_initial_state_counters():

    state = create_policy_state()

    for field in EXPECTED_STATE_FIELDS:

        if field.startswith("total_"):

            assert state[field] == 0


@pytest.mark.unit
def test_initial_state_collections():

    state = create_policy_state()

    assert state["posteriors"] == {}

    assert state["pending_decisions"] == {}

    assert state["processed_feedback"] == {}


@pytest.mark.unit
def test_posterior_schema():

    posterior = create_action_posterior()

    assert set(posterior) == EXPECTED_POSTERIOR_FIELDS


@pytest.mark.unit
def test_initial_posterior_values():

    posterior = create_action_posterior()

    assert posterior["alpha"] == 1.0

    assert posterior["beta"] == 1.0

    for field in EXPECTED_POSTERIOR_FIELDS - {
        "alpha",
        "beta",
    }:

        assert posterior[field] == 0


@pytest.mark.unit
def test_policy_state_copy():

    state = create_policy_state()

    copied = copy_policy_state(state)

    assert copied == state

    assert copied is not state

    assert copied["posteriors"] is not state["posteriors"]


@pytest.mark.unit
def test_policy_state_copy_isolation():

    state = create_policy_state()

    copied = copy_policy_state(state)

    copied["total_decisions"] = 10

    assert state["total_decisions"] == 0


@pytest.mark.unit
def test_state_json_serialization():

    state = create_policy_state()

    serialized = json.dumps(
        state,
        allow_nan=False,
    )

    restored = json.loads(serialized)

    assert restored == state

    validate_policy_state(restored)


@pytest.mark.unit
@pytest.mark.parametrize(
    "field",
    sorted(EXPECTED_STATE_FIELDS),
)
def test_missing_state_fields(field):

    state = create_policy_state()

    state.pop(field)

    with pytest.raises(ValueError):

        validate_policy_state(state)


@pytest.mark.unit
@pytest.mark.parametrize(
    "field",
    sorted(
        field
        for field in EXPECTED_STATE_FIELDS
        if field.startswith("total_")
    ),
)
def test_negative_state_counters(field):

    state = create_policy_state()

    state[field] = -1

    with pytest.raises(ValueError):

        validate_policy_state(state)


@pytest.mark.unit
@pytest.mark.parametrize(
    "successes,failures",
    [
        (0, 0),
        (1, 0),
        (0, 1),
        (5, 5),
        (10, 2),
        (2, 10),
        (100, 0),
        (0, 100),
        (100, 100),
    ],
)
def test_posterior_statistics(
    successes,
    failures,
):

    posterior = create_action_posterior()

    posterior.update({
        "alpha": 1.0 + successes,
        "beta": 1.0 + failures,
        "observations": successes + failures,
        "successes": successes,
        "failures": failures,
    })

    statistics = calculate_posterior_statistics(
        posterior
    )

    alpha = posterior["alpha"]

    beta = posterior["beta"]

    expected_mean = alpha / (alpha + beta)

    expected_variance = (
        alpha * beta
        / (
            (alpha + beta) ** 2
            * (alpha + beta + 1)
        )
    )

    assert statistics["posterior_mean"] == pytest.approx(
        expected_mean
    )

    assert statistics["posterior_variance"] == pytest.approx(
        expected_variance
    )

    assert (
        0
        <= statistics["credible_interval_lower"]
        <= statistics["posterior_mean"]
        <= statistics["credible_interval_upper"]
        <= 1
    )


CONTEXT_ACTION_COMBINATIONS = list(
    product(
        FAILURE_CAUSES,
        ["CARD", "UPI", "NETBANKING", "WALLET", "OTHER"],
        ["LOW", "MEDIUM", "HIGH"],
        ["LOW", "MEDIUM", "HIGH"],
        ["LOW", "MEDIUM", "HIGH"],
        ["FIRST", "SUBSEQUENT"],
        LEARNABLE_ACTIONS,
    )
)


@pytest.mark.regression
@pytest.mark.parametrize(
    (
        "cause,method,bank,customer,"
        "amount,attempt,action"
    ),
    CONTEXT_ACTION_COMBINATIONS,
)
def test_context_action_posterior(
    cause,
    method,
    bank,
    customer,
    amount,
    attempt,
    action,
):

    state = create_policy_state()

    context_key = json.dumps(
        [
            cause,
            method,
            bank,
            customer,
            amount,
            attempt,
        ],
        separators=(",", ":"),
    )

    posterior = get_action_posterior(
        state,
        context_key,
        action,
    )

    assert posterior == create_action_posterior()

    assert posterior is get_action_posterior(
        state,
        context_key,
        action,
    )

    original = deepcopy(posterior)

    statistics = calculate_posterior_statistics(
        posterior
    )

    assert statistics["posterior_mean"] == 0.5

    assert posterior == original

    assert state["total_learning_updates"] == 0

    validate_policy_state(state)
