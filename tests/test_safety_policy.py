
"""Verify recovery safety restrictions and routing."""

from copy import deepcopy
from itertools import product

import pytest

from app.core.constants import FAILURE_CAUSES

from app.recovery.action_space import (
    FAILURE_CAUSE_ACTION_MAPPING,
    RETRY_ACTIONS,
    CUSTOMER_INTERACTION_ACTIONS,
)

from app.recovery.safety_policy import evaluate_safety


@pytest.mark.safety
def test_valid_recovery_routing(
    high_confidence_diagnosis,
    operational_context,
):

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    assert (
        result["routing_status"]
        == "RECOVERY_POLICY_EVALUATION"
    )

    assert set(result["eligible_actions"]) == {
        "IMMEDIATE_RETRY",
        "DELAYED_RETRY",
        "NOTIFY_CUSTOMER",
    }

    assert result["automatic_payment_retry_allowed"] is False


@pytest.mark.safety
def test_low_confidence_routing(
    low_confidence_diagnosis,
    operational_context,
):

    result = evaluate_safety(
        low_confidence_diagnosis,
        operational_context,
    )

    assert result["eligible_actions"] == [
        "MANUAL_REVIEW"
    ]

    assert result["automatic_payment_retry_allowed"] is False


@pytest.mark.safety
@pytest.mark.parametrize(
    "status",
    ["RECOVERED", "CAPTURED", "CANCELLED"],
)
def test_terminal_payment(
    high_confidence_diagnosis,
    operational_context,
    status,
):

    operational_context["payment_status"] = status

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    assert result["eligible_actions"] == [
        "STOP_RETRY"
    ]

    assert result["routing_status"] == "TERMINAL_PAYMENT"


@pytest.mark.safety
@pytest.mark.parametrize(
    "status",
    ["PENDING", "CREATED", "UNKNOWN", None],
)
def test_unverified_payment_state(
    high_confidence_diagnosis,
    operational_context,
    status,
):

    operational_context["payment_status"] = status

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    assert result["eligible_actions"] == [
        "MANUAL_REVIEW"
    ]


@pytest.mark.safety
def test_unresolved_previous_attempt(
    high_confidence_diagnosis,
    operational_context,
):

    operational_context[
        "previous_attempt_resolved"
    ] = False

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    assert result["eligible_actions"] == [
        "MANUAL_REVIEW"
    ]


@pytest.mark.safety
def test_unverified_confidence(
    high_confidence_diagnosis,
    operational_context,
):

    high_confidence_diagnosis[
        "confidence_verified"
    ] = False

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    assert result["eligible_actions"] == [
        "MANUAL_REVIEW"
    ]


@pytest.mark.safety
def test_unavailable_explanation(
    high_confidence_diagnosis,
    operational_context,
):

    high_confidence_diagnosis[
        "explanation_status"
    ] = "UNAVAILABLE"

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    assert result["eligible_actions"] == [
        "MANUAL_REVIEW"
    ]


@pytest.mark.safety
def test_medium_confidence(
    high_confidence_diagnosis,
    operational_context,
):

    high_confidence_diagnosis[
        "confidence_level"
    ] = "MEDIUM"

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    assert result["eligible_actions"] == [
        "MANUAL_REVIEW"
    ]


@pytest.mark.safety
def test_unsupported_failure_cause(
    high_confidence_diagnosis,
    operational_context,
):

    high_confidence_diagnosis[
        "predicted_cause"
    ] = "UNKNOWN_CAUSE"

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    assert result["eligible_actions"] == [
        "MANUAL_REVIEW"
    ]


@pytest.mark.safety
@pytest.mark.parametrize(
    "field,value",
    [
        ("recovery_policy_allowed", False),
        ("manual_review_required", True),
        ("diagnosis_status", "REJECTED"),
    ],
)
def test_recovery_not_authorized(
    high_confidence_diagnosis,
    operational_context,
    field,
    value,
):

    high_confidence_diagnosis[field] = value

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    assert result["eligible_actions"] == [
        "MANUAL_REVIEW"
    ]


@pytest.mark.safety
def test_permanent_decline(
    high_confidence_diagnosis,
    operational_context,
):

    high_confidence_diagnosis[
        "predicted_cause"
    ] = "PERMANENT_DECLINE"

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    assert result["eligible_actions"] == [
        "STOP_RETRY"
    ]

    assert result["routing_status"] == "PERMANENT_FAILURE"


@pytest.mark.safety
@pytest.mark.parametrize(
    "permission",
    [
        "retry_authorized",
        "gateway_retry_allowed",
    ],
)
def test_missing_retry_permission(
    high_confidence_diagnosis,
    operational_context,
    permission,
):

    operational_context[permission] = False

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    assert not (
        set(result["eligible_actions"])
        & set(RETRY_ACTIONS)
    )


@pytest.mark.safety
def test_bank_unavailable(
    high_confidence_diagnosis,
    operational_context,
):

    operational_context["bank_available"] = False

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    assert (
        "IMMEDIATE_RETRY"
        not in result["eligible_actions"]
    )

    assert (
        "DELAYED_RETRY"
        in result["eligible_actions"]
    )


@pytest.mark.safety
def test_customer_contact_not_allowed(
    high_confidence_diagnosis,
    operational_context,
):

    operational_context[
        "customer_contact_allowed"
    ] = False

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    assert not (
        set(result["eligible_actions"])
        & set(CUSTOMER_INTERACTION_ACTIONS)
    )


@pytest.mark.safety
@pytest.mark.parametrize(
    "attempt",
    [1, 2, 3, 4, 10],
)
def test_attempt_limit(
    high_confidence_diagnosis,
    operational_context,
    attempt,
):

    operational_context["attempt_number"] = attempt

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    retries = (
        set(result["eligible_actions"])
        & set(RETRY_ACTIONS)
    )

    if attempt >= 3:

        assert not retries

    else:

        assert retries == set(RETRY_ACTIONS)


@pytest.mark.safety
@pytest.mark.parametrize(
    "attempt",
    [0, -1, None, True, 1.5, "1"],
)
def test_invalid_attempt_number(
    high_confidence_diagnosis,
    operational_context,
    attempt,
):

    operational_context["attempt_number"] = attempt

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    assert result["eligible_actions"] == [
        "MANUAL_REVIEW"
    ]


@pytest.mark.safety
def test_no_eligible_action(
    high_confidence_diagnosis,
    operational_context,
):

    operational_context["retry_authorized"] = False

    operational_context[
        "customer_contact_allowed"
    ] = False

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    assert result["eligible_actions"] == [
        "MANUAL_REVIEW"
    ]

    assert (
        result["routing_status"]
        == "NO_ELIGIBLE_RECOVERY_ACTION"
    )


@pytest.mark.safety
def test_safety_input_integrity(
    high_confidence_diagnosis,
    operational_context,
):

    original_diagnosis = deepcopy(
        high_confidence_diagnosis
    )

    original_context = deepcopy(
        operational_context
    )

    evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    assert high_confidence_diagnosis == original_diagnosis

    assert operational_context == original_context


SAFETY_COMBINATIONS = list(
    product(
        FAILURE_CAUSES,
        [1, 2, 3, 4],
        [False, True],
        [False, True],
        [False, True],
        [False, True],
        [False, True],
    )
)


@pytest.mark.safety
@pytest.mark.regression
@pytest.mark.parametrize(
    (
        "cause,attempt,retry_allowed,"
        "gateway_allowed,contact_allowed,"
        "bank_available,previous_resolved"
    ),
    SAFETY_COMBINATIONS,
)
def test_exhaustive_safety_combinations(
    high_confidence_diagnosis,
    operational_context,
    cause,
    attempt,
    retry_allowed,
    gateway_allowed,
    contact_allowed,
    bank_available,
    previous_resolved,
):

    high_confidence_diagnosis[
        "predicted_cause"
    ] = cause

    operational_context.update({
        "attempt_number": attempt,
        "retry_authorized": retry_allowed,
        "gateway_retry_allowed": gateway_allowed,
        "customer_contact_allowed": contact_allowed,
        "bank_available": bank_available,
        "previous_attempt_resolved": previous_resolved,
    })

    original_diagnosis = deepcopy(
        high_confidence_diagnosis
    )

    original_context = deepcopy(
        operational_context
    )

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    eligible = set(result["eligible_actions"])

    assert eligible

    assert len(result["eligible_actions"]) == len(eligible)

    assert result["automatic_payment_retry_allowed"] is False

    if not previous_resolved:

        expected = {"MANUAL_REVIEW"}

    elif cause == "PERMANENT_DECLINE":

        expected = {"STOP_RETRY"}

    else:

        expected = set(
            FAILURE_CAUSE_ACTION_MAPPING[cause]
        ) - {"MANUAL_REVIEW"}

        if (
            not retry_allowed
            or not gateway_allowed
            or attempt >= 3
        ):

            expected -= set(RETRY_ACTIONS)

        if not bank_available:

            expected.discard("IMMEDIATE_RETRY")

        if not contact_allowed:

            expected -= set(
                CUSTOMER_INTERACTION_ACTIONS
            )

        if not expected:

            expected = {"MANUAL_REVIEW"}

    assert eligible == expected

    assert high_confidence_diagnosis == original_diagnosis

    assert operational_context == original_context
