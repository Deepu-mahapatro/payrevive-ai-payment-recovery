from dataclasses import replace

import pytest

from app.recovery.automatic.policy import (
    RecoveryContext,
    eligible_actions,
)

from app.recovery.automatic.bandit import (
    Posterior,
    select_action,
    update_posterior,
)

from app.recovery.automatic.reward import calculate_reward


BASE = RecoveryContext(
    environment="TEST",
    payment_status="failed",
    order_status="attempted",
    currency="INR",
    outstanding_amount_paise=300000,
    predicted_cause="NETWORK_TRANSIENT",
    confidence=0.95,
    workspace_authorized=True,
    automatic_test_enabled=True,
)


def test_eligible_actions():
    assert "CREATE_PAYMENT_LINK" in eligible_actions(BASE)


@pytest.mark.parametrize("changes", [
    {"environment": "LIVE"},
    {"workspace_authorized": False},
    {"automatic_test_enabled": False},
    {"confidence": 0.50},
    {"currency": "USD"},
    {"outstanding_amount_paise": 1000001},
    {"payment_status": "captured"},
])
def test_unsafe_contexts(changes):
    assert eligible_actions(
        replace(BASE, **changes)
    ) == ("MANUAL_REVIEW",)


@pytest.mark.parametrize("changes", [
    {"order_status": "paid"},
    {"outstanding_amount_paise": 0},
    {"attempt_count": 1},
    {"predicted_cause": "PERMANENT_DECLINE"},
])
def test_stop_conditions(changes):
    assert eligible_actions(
        replace(BASE, **changes)
    ) == ("STOP_RETRY",)


def test_thompson_selection():
    actions = eligible_actions(BASE)

    result = select_action(
        actions,
        {},
        seed=42,
    )

    assert result["selected_action"] in actions


def test_verified_reward():
    reward = calculate_reward(
        environment="TEST",
        outcome_verified=True,
        attribution_verified=True,
        recovered_amount_paise=300000,
        outstanding_amount_paise=300000,
    )

    assert reward == 1.0


def test_pending_reward():
    assert calculate_reward(
        environment="TEST",
        outcome_verified=False,
        attribution_verified=False,
        recovered_amount_paise=0,
        outstanding_amount_paise=300000,
    ) is None


def test_posterior_update():
    result = update_posterior(
        Posterior(),
        1.0,
        environment="TEST",
        outcome_verified=True,
        attribution_verified=True,
    )

    assert result.alpha == 2.0
    assert result.beta == 1.0


def test_live_learning_rejected():
    with pytest.raises(ValueError):
        update_posterior(
            Posterior(),
            1.0,
            environment="LIVE",
            outcome_verified=True,
            attribution_verified=True,
        )


@pytest.mark.parametrize("confidence,expected", [(0.74, "MANUAL_REVIEW"), (0.8, "STOP_RETRY"), (0.99, "STOP_RETRY")])
def test_decline_explanation(confidence, expected):
    from app.recovery.automatic.case_status import explain
    ctx = replace(BASE, predicted_cause="PERMANENT_DECLINE", confidence=confidence)
    assert eligible_actions(ctx)==(expected,)
    message = explain(dict(status="STOPPED" if expected=="STOP_RETRY" else expected,
                           predicted_cause=ctx.predicted_cause,confidence=confidence))
    assert "stops retries" in message
    assert ("74.00%" in message) == (confidence == 0.74)
