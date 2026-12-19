
"""Verify diagnosis, recovery policy and feedback integration."""

import json

from copy import deepcopy

import numpy as np
import pytest

from app.recovery.recovery_pipeline import (
    diagnose_and_recommend_recovery,
)

from app.recovery.posterior_state import (
    create_policy_state,
    validate_policy_state,
    get_action_posterior,
)

from app.recovery.feedback import update_feedback


@pytest.fixture
def recovery_result(
    payment_features,
    operational_context,
    policy_state,
):
    return diagnose_and_recommend_recovery(
        payment_features,
        operational_context,
        policy_state,
        np.random.default_rng(42),
        decision_id="INTEGRATION-001",
    )


@pytest.mark.integration
def test_recovery_recommendation(recovery_result):
    assert (
        recovery_result["decision_status"]
        == "RECOVERY_RECOMMENDED"
    )

    assert (
        recovery_result["selected_action"]
        == "REQUEST_REAUTHENTICATION"
    )

    assert recovery_result["learning_allowed"] is True
    assert recovery_result["feedback_expected"] is True


@pytest.mark.integration
def test_diagnosis_recovery_consistency(recovery_result):
    diagnosis = recovery_result["diagnosis"]

    assert diagnosis["predicted_cause"] == "AUTH_TIMEOUT"
    assert diagnosis["confidence_level"] == "HIGH"
    assert diagnosis["explanation_status"] == "AVAILABLE"

    assert recovery_result["selected_action"] in (
        recovery_result["eligible_actions"]
    )


@pytest.mark.safety
def test_execution_restrictions(recovery_result):
    assert recovery_result["simulation_only"] is True
    assert recovery_result["execution_authorized"] is False

    assert (
        recovery_result["automatic_payment_retry_allowed"]
        is False
    )


@pytest.mark.integration
def test_decision_registration(
    recovery_result,
    policy_state,
):
    decision_id = recovery_result["decision_id"]

    assert decision_id in policy_state["pending_decisions"]
    assert policy_state["total_decisions"] == 1
    assert policy_state["total_feedback"] == 0

    validate_policy_state(policy_state)


@pytest.mark.integration
@pytest.mark.parametrize("success", [True, False])
def test_complete_feedback_cycle(
    recovery_result,
    policy_state,
    success,
):
    feedback = {
        "decision_id": recovery_result["decision_id"],
        "recovery_success": int(success),
        "recovered_amount": 1000.0 if success else 0.0,
        "recovery_cost": 2.0,
        "recovery_time_minutes": 10.0,
    }

    result = update_feedback(
        policy_state,
        feedback,
    )

    assert result["posterior_updated"] is True

    posterior = get_action_posterior(
        policy_state,
        recovery_result["context_key"],
        recovery_result["selected_action"],
    )

    assert posterior["alpha"] == 1 + int(success)
    assert posterior["beta"] == 1 + int(not success)
    assert posterior["observations"] == 1

    assert policy_state["total_feedback"] == 1
    assert policy_state["total_learning_updates"] == 1
    assert policy_state["pending_decisions"] == {}

    validate_policy_state(policy_state)


@pytest.mark.integration
def test_duplicate_feedback_cycle(
    recovery_result,
    policy_state,
):
    feedback = {
        "decision_id": recovery_result["decision_id"],
        "recovery_success": 1,
        "recovered_amount": 1000.0,
        "recovery_cost": 2.0,
        "recovery_time_minutes": 10.0,
    }

    update_feedback(policy_state, feedback)

    original = deepcopy(policy_state)

    duplicate = update_feedback(
        policy_state,
        feedback,
    )

    assert duplicate["posterior_updated"] is False
    assert policy_state == original


@pytest.mark.safety
@pytest.mark.parametrize(
    "status",
    ["RECOVERED", "CAPTURED", "CANCELLED"],
)
def test_terminal_payment_protection(
    payment_features,
    operational_context,
    policy_state,
    status,
):
    operational_context["payment_status"] = status

    original = deepcopy(policy_state)

    result = diagnose_and_recommend_recovery(
        payment_features,
        operational_context,
        policy_state,
        np.random.default_rng(42),
        decision_id="TERMINAL-001",
    )

    assert result["selected_action"] == "STOP_RETRY"
    assert result["learning_allowed"] is False
    assert result["feedback_expected"] is False
    assert result["execution_authorized"] is False

    assert policy_state == original


@pytest.mark.safety
def test_unresolved_previous_attempt(
    payment_features,
    operational_context,
    policy_state,
):
    operational_context[
        "previous_attempt_resolved"
    ] = False

    original = deepcopy(policy_state)

    result = diagnose_and_recommend_recovery(
        payment_features,
        operational_context,
        policy_state,
        np.random.default_rng(42),
        decision_id="UNRESOLVED-001",
    )

    assert result["selected_action"] == "MANUAL_REVIEW"
    assert result["learning_allowed"] is False
    assert result["execution_authorized"] is False

    assert policy_state == original


@pytest.mark.safety
def test_invalid_diagnosis_input(
    payment_features,
    operational_context,
    policy_state,
):
    payment_features.pop("payment_method")

    original = deepcopy(policy_state)

    result = diagnose_and_recommend_recovery(
        payment_features,
        operational_context,
        policy_state,
        np.random.default_rng(42),
        decision_id="INVALID-001",
    )

    assert result["selected_action"] == "MANUAL_REVIEW"
    assert result["learning_allowed"] is False
    assert result["execution_authorized"] is False

    assert policy_state == original


@pytest.mark.safety
def test_customer_permission_restriction(
    payment_features,
    operational_context,
    policy_state,
):
    operational_context[
        "customer_contact_allowed"
    ] = False

    result = diagnose_and_recommend_recovery(
        payment_features,
        operational_context,
        policy_state,
        np.random.default_rng(42),
        decision_id="CONTACT-001",
    )

    assert result["selected_action"] == "MANUAL_REVIEW"
    assert result["learning_allowed"] is False


@pytest.mark.integration
def test_recovery_json_serialization(recovery_result):
    serialized = json.dumps(
        recovery_result,
        allow_nan=False,
    )

    assert json.loads(serialized) == recovery_result


@pytest.mark.integration
def test_recovery_input_integrity(
    payment_features,
    operational_context,
):
    original_features = deepcopy(payment_features)
    original_context = deepcopy(operational_context)

    diagnose_and_recommend_recovery(
        payment_features,
        operational_context,
        create_policy_state(),
        np.random.default_rng(42),
        decision_id="INTEGRITY-001",
    )

    assert payment_features == original_features
    assert operational_context == original_context
