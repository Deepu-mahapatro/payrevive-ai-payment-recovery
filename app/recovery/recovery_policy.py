
"""Integrate safety, contextual selection and recovery learning."""

import json
import logging
import math
import time

from copy import deepcopy
from numbers import Integral, Real
from typing import Any
from uuid import uuid4

from app.recovery.action_space import (
    RECOVERY_POLICY_VERSION,
    LEARNABLE_ACTIONS,
    MANUAL_REVIEW,
    STOP_RETRY,
    get_minimum_delay_minutes,
)

from app.recovery.safety_policy import evaluate_safety

from app.recovery.context_builder import build_context

from app.recovery.posterior_state import (
    validate_policy_state,
    copy_policy_state,
)

from app.recovery.thompson_sampling import (
    select_action,
    validate_selection_response,
)

from app.recovery.feedback import register_decision


logger = logging.getLogger(__name__)

MODEL_VERSION = "1.0.0"

RECOVERY_RECOMMENDED = "RECOVERY_RECOMMENDED"

RECOVERY_POLICY_EVALUATION = "RECOVERY_POLICY_EVALUATION"

SAFETY_ROUTING = "SAFETY_ROUTING"

SAFE_FALLBACK = "SAFE_FALLBACK"

SIMULATION_ONLY = True

AUTOMATIC_PAYMENT_RETRY_ALLOWED = False

EXECUTION_AUTHORIZED = False


class RecoveryPolicyError(ValueError):
    """Represent an invalid recovery policy operation."""


def calculate_latency(start_time: float) -> float:
    """Calculate elapsed decision time in milliseconds."""

    return max(
        0.0,
        (time.perf_counter() - start_time) * 1000,
    )


def validate_decision_identifier(
    decision_id: str | None,
    policy_state: dict[str, Any],
) -> str:
    """Generate or validate a unique decision identifier."""

    if decision_id is None:
        decision_id = str(uuid4())

    if (
        not isinstance(decision_id, str)
        or not decision_id.strip()
    ):
        raise RecoveryPolicyError(
            "Invalid decision identifier."
        )

    if (
        decision_id in policy_state["pending_decisions"]
        or decision_id in policy_state["processed_feedback"]
    ):
        raise RecoveryPolicyError(
            "Decision identifier already exists."
        )

    return decision_id


def validate_payment_amount(value: Any) -> float:
    """Require a positive finite payment amount."""

    if isinstance(value, bool) or not isinstance(value, Real):
        raise RecoveryPolicyError(
            "Payment amount must be numeric."
        )

    amount = float(value)

    if not math.isfinite(amount) or amount <= 0:
        raise RecoveryPolicyError(
            "Payment amount must be positive and finite."
        )

    return amount


def validate_context_consistency(
    diagnosis_payload: dict[str, Any],
    payment_context: dict[str, Any],
    operational_context: dict[str, Any],
) -> None:
    """Prevent conflicting recovery context information."""

    payment_amount = validate_payment_amount(
        payment_context["amount"]
    )

    operational_amount = validate_payment_amount(
        operational_context["amount"]
    )

    if payment_amount != operational_amount:
        raise RecoveryPolicyError(
            "Payment amount mismatch."
        )

    payment_attempt = payment_context["attempt_number"]

    operational_attempt = operational_context["attempt_number"]

    for attempt in (
        payment_attempt,
        operational_attempt,
    ):
        if (
            isinstance(attempt, bool)
            or not isinstance(attempt, Integral)
            or attempt < 1
        ):
            raise RecoveryPolicyError(
                "Invalid attempt number."
            )

    if payment_attempt != operational_attempt:
        raise RecoveryPolicyError(
            "Payment attempt mismatch."
        )

    if (
        payment_context["predicted_cause"]
        != diagnosis_payload["predicted_cause"]
    ):
        raise RecoveryPolicyError(
            "Failure cause mismatch."
        )


def create_recovery_fallback(
    decision_id: str,
    reason: str,
    start_time: float,
    diagnosis_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a safe recommendation without learning."""

    return {
        "decision_id": decision_id,
        "policy_version": RECOVERY_POLICY_VERSION,
        "model_version": MODEL_VERSION,
        "decision_status": "MANUAL_REVIEW_REQUIRED",
        "selected_action": MANUAL_REVIEW,
        "selection_method": SAFE_FALLBACK,
        "eligible_actions": [MANUAL_REVIEW],
        "context": None,
        "context_key": None,
        "sampled_probability": None,
        "posterior_mean": None,
        "action_scores": [],
        "diagnosis": deepcopy(diagnosis_payload),
        "reason": reason,
        "learning_allowed": False,
        "feedback_expected": False,
        "simulation_only": SIMULATION_ONLY,
        "automatic_payment_retry_allowed": (
            AUTOMATIC_PAYMENT_RETRY_ALLOWED
        ),
        "execution_authorized": EXECUTION_AUTHORIZED,
        "latency_ms": calculate_latency(start_time),
    }


def create_safety_decision(
    decision_id: str,
    diagnosis_payload: dict[str, Any],
    safety_result: dict[str, Any],
    amount: float,
    start_time: float,
) -> dict[str, Any]:
    """Return a nonlearnable safety-routing decision."""

    eligible_actions = safety_result["eligible_actions"]

    if (
        len(eligible_actions) != 1
        or eligible_actions[0] not in (
            MANUAL_REVIEW,
            STOP_RETRY,
        )
    ):
        raise RecoveryPolicyError(
            "Invalid safety-routing action."
        )

    return {
        "decision_id": decision_id,
        "policy_version": RECOVERY_POLICY_VERSION,
        "model_version": MODEL_VERSION,
        "decision_status": safety_result["routing_status"],
        "selected_action": eligible_actions[0],
        "selection_method": SAFETY_ROUTING,
        "eligible_actions": deepcopy(eligible_actions),
        "excluded_actions": deepcopy(
            safety_result["excluded_actions"]
        ),
        "context": None,
        "context_key": None,
        "sampled_probability": None,
        "posterior_mean": None,
        "action_scores": [],
        "diagnosis": deepcopy(diagnosis_payload),
        "amount": amount,
        "reason": "; ".join(safety_result["reasons"]),
        "learning_allowed": False,
        "feedback_expected": False,
        "simulation_only": SIMULATION_ONLY,
        "automatic_payment_retry_allowed": (
            AUTOMATIC_PAYMENT_RETRY_ALLOWED
        ),
        "execution_authorized": EXECUTION_AUTHORIZED,
        "latency_ms": calculate_latency(start_time),
    }


def create_recommended_decision(
    decision_id: str,
    diagnosis_payload: dict[str, Any],
    safety_result: dict[str, Any],
    context_result: dict[str, Any],
    selection: dict[str, Any],
    amount: float,
    start_time: float,
) -> dict[str, Any]:
    """Construct a learnable recovery recommendation."""

    validate_selection_response(selection)

    selected_action = selection["selected_action"]

    if selected_action not in LEARNABLE_ACTIONS:
        raise RecoveryPolicyError(
            "Selected action is not learnable."
        )

    if selected_action not in safety_result["eligible_actions"]:
        raise RecoveryPolicyError(
            "Selected action is not authorized."
        )

    if set(selection["eligible_actions"]) != set(
        safety_result["eligible_actions"]
    ):
        raise RecoveryPolicyError(
            "Eligible action mismatch."
        )

    if selection["context_key"] != context_result["context_key"]:
        raise RecoveryPolicyError(
            "Selection context mismatch."
        )

    return {
        "decision_id": decision_id,
        "policy_version": RECOVERY_POLICY_VERSION,
        "model_version": MODEL_VERSION,
        "decision_status": RECOVERY_RECOMMENDED,
        "selected_action": selected_action,
        "selection_method": selection["selection_method"],
        "eligible_actions": deepcopy(
            selection["eligible_actions"]
        ),
        "excluded_actions": deepcopy(
            safety_result["excluded_actions"]
        ),
        "context": deepcopy(context_result["context"]),
        "context_key": context_result["context_key"],
        "sampled_probability": selection["sampled_probability"],
        "posterior_mean": selection["posterior_mean"],
        "action_scores": deepcopy(selection["action_scores"]),
        "diagnosis": deepcopy(diagnosis_payload),
        "amount": amount,
        "minimum_delay_minutes": get_minimum_delay_minutes(
            selected_action
        ),
        "reason": (
            "Highest sampled probability among eligible actions"
        ),
        "learning_allowed": True,
        "feedback_expected": True,
        "simulation_only": SIMULATION_ONLY,
        "automatic_payment_retry_allowed": (
            AUTOMATIC_PAYMENT_RETRY_ALLOWED
        ),
        "execution_authorized": EXECUTION_AUTHORIZED,
        "latency_ms": calculate_latency(start_time),
    }


def validate_recovery_response(
    response: dict[str, Any],
) -> None:
    """Validate recovery response integrity."""

    if not isinstance(response, dict):
        raise RecoveryPolicyError(
            "Invalid recovery response."
        )

    if response["simulation_only"] is not True:
        raise RecoveryPolicyError(
            "Simulation restriction violated."
        )

    if response["automatic_payment_retry_allowed"] is not False:
        raise RecoveryPolicyError(
            "Automatic retry is prohibited."
        )

    if response["execution_authorized"] is not False:
        raise RecoveryPolicyError(
            "Payment execution is prohibited."
        )

    selected_action = response["selected_action"]

    if selected_action not in response["eligible_actions"]:
        raise RecoveryPolicyError(
            "Selected action is not eligible."
        )

    latency = response["latency_ms"]

    if not math.isfinite(latency) or latency < 0:
        raise RecoveryPolicyError(
            "Invalid decision latency."
        )

    if response["learning_allowed"] is True:

        if (
            selected_action not in LEARNABLE_ACTIONS
            or response["feedback_expected"] is not True
            or response["decision_status"] != RECOVERY_RECOMMENDED
            or response["context"] is None
            or response["context_key"] is None
            or not response["action_scores"]
        ):
            raise RecoveryPolicyError(
                "Invalid learnable recovery response."
            )

    elif response["learning_allowed"] is False:

        if (
            selected_action not in (
                MANUAL_REVIEW,
                STOP_RETRY,
            )
            or response["feedback_expected"] is not False
            or response["context"] is not None
            or response["context_key"] is not None
            or response["sampled_probability"] is not None
            or response["posterior_mean"] is not None
            or response["action_scores"]
        ):
            raise RecoveryPolicyError(
                "Invalid nonlearnable recovery response."
            )

    else:
        raise RecoveryPolicyError(
            "Invalid learning permission."
        )

    json.dumps(response, allow_nan=False)


def make_recovery_decision(
    diagnosis_payload: dict[str, Any],
    payment_context: dict[str, Any],
    operational_context: dict[str, Any],
    policy_state: dict[str, Any],
    rng: Any,
    decision_id: str | None = None,
) -> dict[str, Any]:
    """Generate a safe contextual recovery recommendation."""

    start_time = time.perf_counter()

    validate_policy_state(policy_state)

    decision_id = validate_decision_identifier(
        decision_id,
        policy_state,
    )

    try:

        if not isinstance(payment_context, dict):
            raise RecoveryPolicyError(
                "Invalid payment context."
            )

        amount = validate_payment_amount(
            payment_context["amount"]
        )

        safety_result = evaluate_safety(
            diagnosis_payload,
            operational_context,
        )

        if (
            safety_result["routing_status"]
            != RECOVERY_POLICY_EVALUATION
        ):

            response = create_safety_decision(
                decision_id,
                diagnosis_payload,
                safety_result,
                amount,
                start_time,
            )

            validate_recovery_response(response)

            return response

        validate_context_consistency(
            diagnosis_payload,
            payment_context,
            operational_context,
        )

        trusted_context = deepcopy(payment_context)

        trusted_context["predicted_cause"] = (
            diagnosis_payload["predicted_cause"]
        )

        trusted_context["attempt_number"] = (
            operational_context["attempt_number"]
        )

        trusted_context["amount"] = amount

        context_result = build_context(trusted_context)

        # Isolate state changes until the decision is valid.
        working_state = copy_policy_state(policy_state)

        selection = select_action(
            context_result["context_key"],
            safety_result["eligible_actions"],
            working_state,
            rng,
        )

        response = create_recommended_decision(
            decision_id,
            diagnosis_payload,
            safety_result,
            context_result,
            selection,
            amount,
            start_time,
        )

        validate_recovery_response(response)

        register_decision(
            working_state,
            deepcopy(response),
        )

        validate_policy_state(working_state)

        # Commit the validated in-memory state.
        policy_state.update(working_state)

        return response

    except Exception as error:

        logger.warning(
            "Recovery decision safely rejected: %s",
            type(error).__name__,
        )

        response = create_recovery_fallback(
            decision_id=decision_id,
            reason="RECOVERY_DECISION_FAILED",
            start_time=start_time,
            diagnosis_payload=None,
        )

        validate_recovery_response(response)

        return response
