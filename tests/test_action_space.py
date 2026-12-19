
"""Verify recovery actions and failure compatibility."""

import pytest

from app.core.constants import FAILURE_CAUSES

from app.recovery.action_space import (
    RECOVERY_ACTIONS,
    LEARNABLE_ACTIONS,
    NON_LEARNABLE_ACTIONS,
    RETRY_ACTIONS,
    CUSTOMER_INTERACTION_ACTIONS,
    RECOVERY_ACTION_CONFIG,
    FAILURE_CAUSE_ACTION_MAPPING,
    MAX_RETRY_ATTEMPTS,
    DELAYED_RETRY_MINUTES,
)


EXPECTED_MAPPING = {
    "AUTH_TIMEOUT": {
        "REQUEST_REAUTHENTICATION",
        "NOTIFY_CUSTOMER",
        "MANUAL_REVIEW",
    },
    "BANK_DOWNTIME": {
        "DELAYED_RETRY",
        "NOTIFY_CUSTOMER",
        "MANUAL_REVIEW",
    },
    "INSUFFICIENT_FUNDS": {
        "NOTIFY_CUSTOMER",
        "MANUAL_REVIEW",
    },
    "MERCHANT_ERROR": {
        "ESCALATE_MERCHANT",
        "MANUAL_REVIEW",
    },
    "NETWORK_TRANSIENT": {
        "IMMEDIATE_RETRY",
        "DELAYED_RETRY",
        "NOTIFY_CUSTOMER",
        "MANUAL_REVIEW",
    },
    "PERMANENT_DECLINE": {
        "STOP_RETRY",
    },
    "WRONG_CREDENTIALS": {
        "REQUEST_CORRECTION",
        "NOTIFY_CUSTOMER",
        "MANUAL_REVIEW",
    },
}


@pytest.mark.unit
def test_recovery_action_count():

    assert len(RECOVERY_ACTIONS) == 8

    assert len(set(RECOVERY_ACTIONS)) == 8


@pytest.mark.unit
def test_learnable_action_count():

    assert len(LEARNABLE_ACTIONS) == 6


@pytest.mark.unit
def test_non_learnable_actions():

    assert set(NON_LEARNABLE_ACTIONS) == {
        "MANUAL_REVIEW",
        "STOP_RETRY",
    }


@pytest.mark.unit
def test_action_group_consistency():

    learnable = set(LEARNABLE_ACTIONS)

    non_learnable = set(NON_LEARNABLE_ACTIONS)

    assert learnable.isdisjoint(non_learnable)

    assert (
        learnable | non_learnable
        == set(RECOVERY_ACTIONS)
    )


@pytest.mark.unit
def test_retry_actions():

    assert set(RETRY_ACTIONS) == {
        "IMMEDIATE_RETRY",
        "DELAYED_RETRY",
    }


@pytest.mark.unit
def test_customer_interaction_actions():

    assert set(CUSTOMER_INTERACTION_ACTIONS) == {
        "REQUEST_REAUTHENTICATION",
        "REQUEST_CORRECTION",
        "NOTIFY_CUSTOMER",
    }


@pytest.mark.safety
def test_retry_limit():

    assert MAX_RETRY_ATTEMPTS == 3


@pytest.mark.safety
def test_delayed_retry_duration():

    assert DELAYED_RETRY_MINUTES == 15


@pytest.mark.unit
def test_failure_cause_coverage():

    assert set(FAILURE_CAUSE_ACTION_MAPPING) == set(
        FAILURE_CAUSES
    )


@pytest.mark.regression
@pytest.mark.parametrize(
    "cause",
    FAILURE_CAUSES,
)
def test_failure_action_mapping(cause):

    assert set(
        FAILURE_CAUSE_ACTION_MAPPING[cause]
    ) == EXPECTED_MAPPING[cause]


@pytest.mark.unit
@pytest.mark.parametrize(
    "action",
    RECOVERY_ACTIONS,
)
def test_action_configuration(action):

    configuration = RECOVERY_ACTION_CONFIG[action]

    assert configuration["description"]

    assert isinstance(
        configuration["requires_retry_authorization"],
        bool,
    )

    assert isinstance(
        configuration["requires_customer_interaction"],
        bool,
    )

    assert configuration["minimum_delay_minutes"] >= 0


@pytest.mark.safety
@pytest.mark.parametrize(
    "action",
    RECOVERY_ACTIONS,
)
def test_retry_authorization_configuration(action):

    configuration = RECOVERY_ACTION_CONFIG[action]

    assert (
        configuration["requires_retry_authorization"]
        == (action in RETRY_ACTIONS)
    )


@pytest.mark.safety
@pytest.mark.parametrize(
    "action",
    RECOVERY_ACTIONS,
)
def test_customer_permission_configuration(action):

    configuration = RECOVERY_ACTION_CONFIG[action]

    assert (
        configuration["requires_customer_interaction"]
        == (action in CUSTOMER_INTERACTION_ACTIONS)
    )


@pytest.mark.safety
def test_permanent_failure_mapping():

    assert set(
        FAILURE_CAUSE_ACTION_MAPPING[
            "PERMANENT_DECLINE"
        ]
    ) == {"STOP_RETRY"}


@pytest.mark.safety
def test_delayed_action_configuration():

    assert (
        RECOVERY_ACTION_CONFIG["DELAYED_RETRY"][
            "minimum_delay_minutes"
        ]
        == 15
    )


@pytest.mark.unit
def test_action_configuration_immutable():

    with pytest.raises(TypeError):

        RECOVERY_ACTION_CONFIG[
            "IMMEDIATE_RETRY"
        ]["minimum_delay_minutes"] = 999
