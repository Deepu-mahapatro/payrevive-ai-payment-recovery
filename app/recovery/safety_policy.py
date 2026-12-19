
"""Operational safety filtering for payment recovery recommendations."""

from collections.abc import Mapping
from numbers import Integral
from typing import Any

from app.recovery.action_space import (
    MANUAL_REVIEW,
    STOP_RETRY,
    IMMEDIATE_RETRY,
    RETRY_ACTIONS,
    CUSTOMER_INTERACTION_ACTIONS,
    MAX_RETRY_ATTEMPTS,
    FAILURE_CAUSE_ACTION_MAPPING,
    get_learnable_candidate_actions,
)


TERMINAL_PAYMENT_STATUSES = frozenset({
    "RECOVERED",
    "CAPTURED",
    "CANCELLED",
})

REQUIRED_PAYMENT_STATUS = "FAILED"

REQUIRED_CONFIDENCE_LEVEL = "HIGH"

REQUIRED_DIAGNOSIS_STATUS = "ACCEPTED"

REQUIRED_EXPLANATION_STATUS = "AVAILABLE"


def build_safety_response(
    eligible_actions: list[str],
    routing_status: str,
    reasons: list[str],
    excluded_actions: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Build a standardized safety response."""

    return {
        "eligible_actions": list(eligible_actions),
        "routing_status": routing_status,
        "reasons": list(reasons),
        "excluded_actions": {
            action: list(action_reasons)
            for action, action_reasons
            in (excluded_actions or {}).items()
        },
        "automatic_payment_retry_allowed": False,
    }


def create_manual_review_response(
    routing_status: str,
    reason: str,
    excluded_actions: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Route a payment to manual review."""

    return build_safety_response(
        eligible_actions=[MANUAL_REVIEW],
        routing_status=routing_status,
        reasons=[reason],
        excluded_actions=excluded_actions,
    )


def create_stop_retry_response(
    routing_status: str,
    reason: str,
) -> dict[str, Any]:
    """Prevent further recovery attempts."""

    return build_safety_response(
        eligible_actions=[STOP_RETRY],
        routing_status=routing_status,
        reasons=[reason],
    )


def is_valid_attempt_number(
    attempt_number: Any,
) -> bool:
    """Validate a positive integer attempt number."""

    return (
        isinstance(attempt_number, Integral)
        and not isinstance(attempt_number, bool)
        and attempt_number >= 1
    )


def evaluate_action_restrictions(
    action: str,
    operational_context: Mapping[str, Any],
    attempt_number: int,
) -> list[str]:
    """Collect all applicable action restrictions."""

    reasons = []

    if action in RETRY_ACTIONS:

        if operational_context.get(
            "retry_authorized"
        ) is not True:

            reasons.append(
                "Retry authorization missing"
            )

        if operational_context.get(
            "gateway_retry_allowed"
        ) is not True:

            reasons.append(
                "Gateway retry permission missing"
            )

        if attempt_number >= MAX_RETRY_ATTEMPTS:

            reasons.append(
                "Attempt limit reached"
            )

        if (
            action == IMMEDIATE_RETRY
            and operational_context.get(
                "bank_available"
            ) is not True
        ):

            reasons.append(
                "Bank availability not confirmed"
            )

    if action in CUSTOMER_INTERACTION_ACTIONS:

        if operational_context.get(
            "customer_contact_allowed"
        ) is not True:

            reasons.append(
                "Customer contact permission missing"
            )

    return reasons


def evaluate_safety(
    diagnosis_payload: Mapping[str, Any],
    operational_context: Mapping[str, Any],
) -> dict[str, Any]:
    """Evaluate recovery eligibility and safety restrictions."""

    # Validate input mappings
    if not isinstance(diagnosis_payload, Mapping):

        return create_manual_review_response(
            "INVALID_DIAGNOSIS",
            "Diagnosis payload is invalid",
        )

    if not isinstance(operational_context, Mapping):

        return create_manual_review_response(
            "INVALID_CONTEXT",
            "Operational context is invalid",
        )

    payment_status = operational_context.get(
        "payment_status"
    )

    # Reject malformed payment statuses safely
    if not isinstance(payment_status, str):

        return create_manual_review_response(
            "UNVERIFIED_PAYMENT_STATE",
            "Payment failure state is not confirmed",
        )

    # Prevent recovery for terminal payments
    if payment_status in TERMINAL_PAYMENT_STATUSES:

        return create_stop_retry_response(
            "TERMINAL_PAYMENT",
            "Payment is already in a terminal state",
        )

    # Require a confirmed payment failure
    if payment_status != REQUIRED_PAYMENT_STATUS:

        return create_manual_review_response(
            "UNVERIFIED_PAYMENT_STATE",
            "Payment failure state is not confirmed",
        )

    # Require previous attempt resolution
    if operational_context.get(
        "previous_attempt_resolved"
    ) is not True:

        return create_manual_review_response(
            "UNRESOLVED_PREVIOUS_ATTEMPT",
            "Previous payment attempt remains unresolved",
        )

    # Require verified diagnosis confidence
    if diagnosis_payload.get(
        "confidence_verified"
    ) is not True:

        return create_manual_review_response(
            "UNVERIFIED_CONFIDENCE",
            "Diagnosis confidence is not verified",
        )

    failure_cause = diagnosis_payload.get(
        "predicted_cause"
    )

    # Validate the predicted failure cause
    if (
        not isinstance(failure_cause, str)
        or failure_cause not in FAILURE_CAUSE_ACTION_MAPPING
    ):

        return create_manual_review_response(
            "UNSUPPORTED_DIAGNOSIS",
            "Failure cause is unsupported",
        )

    # Require an available explanation
    explanation_status = diagnosis_payload.get(
        "explanation_status"
    )

    if (
        not isinstance(explanation_status, str)
        or explanation_status != REQUIRED_EXPLANATION_STATUS
    ):

        return create_manual_review_response(
            "EXPLANATION_UNAVAILABLE",
            "Reliable explanation is unavailable",
        )

    confidence_level = diagnosis_payload.get(
        "confidence_level"
    )

    # Route medium confidence to verification
    if (
        isinstance(confidence_level, str)
        and confidence_level == "MEDIUM"
    ):

        return create_manual_review_response(
            "ADDITIONAL_VERIFICATION",
            "Medium confidence requires verification",
        )

    # Require high confidence
    if (
        not isinstance(confidence_level, str)
        or confidence_level != REQUIRED_CONFIDENCE_LEVEL
    ):

        return create_manual_review_response(
            "MANUAL_REVIEW_REQUIRED",
            "Diagnosis confidence is insufficient",
        )

    diagnosis_status = diagnosis_payload.get(
        "diagnosis_status"
    )

    # Enforce confidence policy permissions
    if (
        not isinstance(diagnosis_status, str)
        or diagnosis_status != REQUIRED_DIAGNOSIS_STATUS
        or diagnosis_payload.get(
            "recovery_policy_allowed"
        ) is not True
        or diagnosis_payload.get(
            "manual_review_required"
        ) is not False
    ):

        return create_manual_review_response(
            "RECOVERY_NOT_AUTHORIZED",
            "Confidence policy does not allow recovery",
        )

    # Prevent retries for permanent failures
    if failure_cause == "PERMANENT_DECLINE":

        return create_stop_retry_response(
            "PERMANENT_FAILURE",
            "Permanent decline must not be retried",
        )

    attempt_number = operational_context.get(
        "attempt_number"
    )

    # Validate the attempt number
    if not is_valid_attempt_number(attempt_number):

        return create_manual_review_response(
            "INVALID_ATTEMPT_NUMBER",
            "Attempt number is invalid",
        )

    # Retrieve learnable recovery candidates
    candidates = get_learnable_candidate_actions(
        failure_cause
    )

    eligible_actions = []

    excluded_actions = {}

    # Evaluate every candidate action
    for action in candidates:

        restrictions = evaluate_action_restrictions(
            action=action,
            operational_context=operational_context,
            attempt_number=int(attempt_number),
        )

        if restrictions:

            excluded_actions[action] = restrictions

        else:

            eligible_actions.append(action)

    # Route payments without eligible actions
    if not eligible_actions:

        return create_manual_review_response(
            "NO_ELIGIBLE_RECOVERY_ACTION",
            "No eligible learnable recovery action",
            excluded_actions=excluded_actions,
        )

    # Return eligible recovery recommendations
    return build_safety_response(
        eligible_actions=eligible_actions,
        routing_status="RECOVERY_POLICY_EVALUATION",
        reasons=[
            "Confidence and safety checks passed"
        ],
        excluded_actions=excluded_actions,
    )
