"""Validate payment recovery context and safety eligibility."""

import math

from copy import deepcopy
from typing import Any

from pydantic import ValidationError

from app.core.constants import FAILURE_CAUSES

from app.schemas.recovery_context import (
    RecoveryOperationalContext,
    RecoveryPaymentContext,
    RecoveryEligibilityResult,
)


EXPECTED_MODEL_VERSION = "1.0.0"

EXPECTED_CALIBRATION_VERSION = "1.0.0"

EXPECTED_CALIBRATION_METHOD = "Sigmoid"

SUPPORTED_PAYMENT_METHODS = {
    "card",
    "netbanking",
    "upi",
    "wallet",
}

TERMINAL_PAYMENT_STATUSES = {
    "captured",
    "refunded",
    "cancelled",
    "recovered",
}

REQUIRED_FEATURES = (
    "error_source",
    "error_step",
    "error_reason",
    "payment_method",
    "amount_bucket",
    "hour_of_day",
    "day_of_week",
    "bank_success_rate_1h",
    "bank_failure_count_1h",
    "method_success_rate_1h",
    "customer_success_rate_30d",
    "customer_failure_count_7d",
    "is_month_end",
    "is_maintenance_window",
)


def is_valid_number(
    value: Any,
    minimum: float,
    maximum: float,
) -> bool:

    return (
        type(value) in (int, float)
        and math.isfinite(value)
        and minimum <= value <= maximum
    )


def validate_prediction(
    prediction: Any,
    payment: Any,
) -> list[str]:

    reasons = []

    if prediction is None:

        return ["DIAGNOSIS_NOT_AVAILABLE"]

    if prediction.payment_id != payment.id:

        return ["DIAGNOSIS_PAYMENT_MISMATCH"]

    if prediction.recovery_blocked is not True:

        reasons.append(
            "INVALID_DIAGNOSIS_SAFETY_FLAGS"
        )

    if (
        prediction.automatic_payment_retry_allowed
        is not False
        or prediction.manual_review_required
        is not True
    ):

        reasons.append(
            "INVALID_DIAGNOSIS_SAFETY_FLAGS"
        )

    if prediction.diagnosis_status != "ACCEPTED":

        reasons.append(
            "DIAGNOSIS_NOT_ACCEPTED"
        )

    if prediction.confidence_level != "HIGH":

        reasons.append(
            "HIGH_CONFIDENCE_REQUIRED"
        )

    if prediction.predicted_cause not in FAILURE_CAUSES:

        reasons.append(
            "UNSUPPORTED_FAILURE_CAUSE"
        )

    if not is_valid_number(
        prediction.confidence,
        0.80,
        1.0,
    ):

        reasons.append(
            "INVALID_OR_INSUFFICIENT_CONFIDENCE"
        )

    if not is_valid_number(
        prediction.normalized_entropy,
        0.0,
        0.50,
    ):

        reasons.append(
            "INVALID_OR_EXCESSIVE_ENTROPY"
        )

    if not is_valid_number(
        prediction.probability_margin,
        0.20,
        1.0,
    ):

        reasons.append(
            "INVALID_OR_INSUFFICIENT_MARGIN"
        )

    if prediction.model_version != EXPECTED_MODEL_VERSION:

        reasons.append(
            "MODEL_VERSION_MISMATCH"
        )

    if (
        prediction.calibration_version
        != EXPECTED_CALIBRATION_VERSION
    ):

        reasons.append(
            "CALIBRATION_VERSION_MISMATCH"
        )

    if (
        prediction.calibration_method
        != EXPECTED_CALIBRATION_METHOD
    ):

        reasons.append(
            "CALIBRATION_METHOD_MISMATCH"
        )

    probabilities = prediction.class_probabilities

    valid_probabilities = (
        isinstance(probabilities, dict)
        and set(probabilities) == set(FAILURE_CAUSES)
        and all(
            is_valid_number(value, 0.0, 1.0)
            for value in probabilities.values()
        )
    )

    if not valid_probabilities:

        reasons.append(
            "INVALID_CLASS_PROBABILITIES"
        )

    else:

        if not math.isclose(
            sum(probabilities.values()),
            1.0,
            abs_tol=1e-6,
        ):

            reasons.append(
                "INVALID_PROBABILITY_SUM"
            )

        predicted_cause = max(
            probabilities,
            key=probabilities.get,
        )

        if predicted_cause != prediction.predicted_cause:

            reasons.append(
                "PREDICTED_CAUSE_MISMATCH"
            )

        confidence = probabilities[predicted_cause]

        if (
            not is_valid_number(
                prediction.confidence,
                0.0,
                1.0,
            )
            or not math.isclose(
                confidence,
                prediction.confidence,
                abs_tol=1e-8,
            )
        ):

            reasons.append(
                "CONFIDENCE_PROBABILITY_MISMATCH"
            )

        ordered = sorted(
            probabilities.values(),
            reverse=True,
        )

        margin = ordered[0] - ordered[1]

        entropy = -sum(
            value * math.log(value)
            for value in probabilities.values()
            if value > 0
        ) / math.log(len(FAILURE_CAUSES))

        if (
            not is_valid_number(
                prediction.probability_margin,
                0.0,
                1.0,
            )
            or not math.isclose(
                margin,
                prediction.probability_margin,
                abs_tol=1e-6,
            )
        ):

            reasons.append(
                "PROBABILITY_MARGIN_MISMATCH"
            )

        if (
            not is_valid_number(
                prediction.normalized_entropy,
                0.0,
                1.0,
            )
            or not math.isclose(
                entropy,
                prediction.normalized_entropy,
                abs_tol=1e-6,
            )
        ):

            reasons.append(
                "NORMALIZED_ENTROPY_MISMATCH"
            )

    features = prediction.input_features

    if (
        not isinstance(features, dict)
        or set(features) != set(REQUIRED_FEATURES)
        or any(
            features.get(name) is None
            for name in REQUIRED_FEATURES
        )
    ):

        reasons.append(
            "INCOMPLETE_ML_FEATURES"
        )

    else:

        if features["payment_method"] != payment.method:

            reasons.append(
                "PAYMENT_METHOD_MISMATCH"
            )

        for field in (
            "error_source",
            "error_step",
            "error_reason",
        ):

            if features[field] != getattr(
                payment,
                field,
            ):

                reasons.append(
                    "PAYMENT_FEATURE_MISMATCH"
                )

        for field in (
            "bank_success_rate_1h",
            "customer_success_rate_30d",
        ):

            if not is_valid_number(
                features[field],
                0.0,
                1.0,
            ):

                reasons.append(
                    "INVALID_RELIABILITY_FEATURES"
                )

    compatibility = prediction.compatibility

    if (
        not isinstance(compatibility, dict)
        or compatibility.get("is_compatible") is not True
        or compatibility.get("available_feature_count") != 14
        or compatibility.get("processed_feature_count") != 44
    ):

        reasons.append(
            "ML_COMPATIBILITY_NOT_CONFIRMED"
        )

    diagnosis = prediction.diagnosis_payload

    if not isinstance(diagnosis, dict):

        reasons.append(
            "DIAGNOSIS_PAYLOAD_UNAVAILABLE"
        )

    else:

        expected_values = {
            "diagnosis_status": "ACCEPTED",
            "confidence_level": "HIGH",
            "predicted_cause": prediction.predicted_cause,
            "confidence": prediction.confidence,
            "model_version": prediction.model_version,
            "calibration_method": (
                prediction.calibration_method
            ),
            "probabilities": (
                prediction.class_probabilities
            ),
            "normalized_entropy": (
                prediction.normalized_entropy
            ),
            "probability_margin": (
                prediction.probability_margin
            ),
            "explanation_status": "AVAILABLE",
            "explanation": prediction.explanation,
        }

        if any(
            diagnosis.get(key) != value
            for key, value in expected_values.items()
        ):

            reasons.append(
                "DIAGNOSIS_PAYLOAD_MISMATCH"
            )

        if (
            diagnosis.get("recovery_policy_allowed")
            is not True
            or diagnosis.get("manual_review_required")
            is not False
            or diagnosis.get(
                "automatic_payment_retry_allowed"
            ) is not False
        ):

            reasons.append(
                "DIAGNOSIS_POLICY_NOT_ELIGIBLE"
            )

    explanation = prediction.explanation

    if (
        not isinstance(explanation, dict)
        or explanation.get("method") != "SHAP"
        or explanation.get("explained_class")
        != prediction.predicted_cause
    ):

        reasons.append(
            "EXPLANATION_NOT_VERIFIED"
        )

    else:

        try:

            from app.schemas.diagnosis import (
                SHAPExplanation,
            )

            SHAPExplanation.model_validate(
                explanation
            )

            contributions = explanation[
                "all_feature_contributions"
            ]

            if (
                len(contributions) != 14
                or {
                    item["feature"]
                    for item in contributions
                } != set(REQUIRED_FEATURES)
                or not is_valid_number(
                    abs(explanation["additivity_error"]),
                    0.0,
                    1e-4,
                )
            ):

                reasons.append(
                    "INVALID_EXPLANATION_CONTRIBUTIONS"
                )

        except (
            ValidationError,
            KeyError,
            TypeError,
            ValueError,
        ):

            reasons.append(
                "INVALID_EXPLANATION_PAYLOAD"
            )

    return list(dict.fromkeys(reasons))


def evaluate_recovery_eligibility(
    *,
    payment: Any,
    order: Any,
    prediction: Any,
    operation: RecoveryOperationalContext | None = None,
) -> RecoveryEligibilityResult:

    if operation is None:

        operation = RecoveryOperationalContext()

    reasons = []

    terminal = False

    payment_status = payment.status

    order_status = (
        order.status
        if order is not None
        else None
    )

    outstanding = (
        order.amount_due
        if order is not None
        else None
    )

    base = {
        "payment_id": payment.razorpay_payment_id,
        "order_id": (
            order.razorpay_order_id
            if order is not None
            else None
        ),
        "prediction_id": (
            str(prediction.id)
            if prediction is not None
            else None
        ),
        "payment_status": payment_status,
        "order_status": order_status,
        "diagnosis_status": (
            prediction.diagnosis_status
            if prediction is not None
            else None
        ),
        "currency": payment.currency,
        "payment_amount_paise": payment.amount,
        "outstanding_amount_paise": outstanding,
        "order_attempts": (
            order.attempts
            if order is not None
            else None
        ),
        "recovery_attempt_number": (
            operation.attempt_number
        ),
    }

    if (
        payment_status in TERMINAL_PAYMENT_STATUSES
        or payment.captured is True
    ):

        terminal = True

        reasons.append(
            "TERMINAL_PAYMENT"
        )

    elif payment_status != "failed":

        reasons.append(
            "PAYMENT_FAILURE_NOT_CONFIRMED"
        )

    if (
        type(payment.amount) is not int
        or payment.amount <= 0
    ):

        reasons.append(
            "INVALID_PAYMENT_AMOUNT"
        )

    if payment.currency != "INR":

        reasons.append(
            "UNSUPPORTED_CURRENCY"
        )

    if payment.method not in SUPPORTED_PAYMENT_METHODS:

        reasons.append(
            "UNSUPPORTED_PAYMENT_METHOD"
        )

    if order is None:

        reasons.append(
            "ORDER_NOT_AVAILABLE"
        )

    else:

        if payment.order_id != order.id:

            reasons.append(
                "PAYMENT_ORDER_MISMATCH"
            )

        if order.currency != payment.currency:

            reasons.append(
                "ORDER_CURRENCY_MISMATCH"
            )

        if order.status == "paid":

            terminal = True

            reasons.append(
                "ORDER_ALREADY_PAID"
            )

        elif order.status not in {
            "created",
            "attempted",
        }:

            reasons.append(
                "ORDER_STATUS_NOT_VERIFIED"
            )

        valid_amounts = (
            type(order.amount) is int
            and type(order.amount_paid) is int
            and type(order.amount_due) is int
            and order.amount > 0
            and order.amount_paid >= 0
            and order.amount_due >= 0
            and (
                order.amount_paid
                + order.amount_due
                == order.amount
            )
        )

        if not valid_amounts:

            reasons.append(
                "INVALID_ORDER_AMOUNT"
            )

        elif order.amount_due == 0:

            terminal = True

            reasons.append(
                "NO_OUTSTANDING_ORDER_AMOUNT"
            )

        elif payment.amount != order.amount_due:

            reasons.append(
                "PAYMENT_OUTSTANDING_AMOUNT_MISMATCH"
            )

    reasons.extend(
        validate_prediction(
            prediction,
            payment,
        )
    )

    if operation.attempt_number is None:

        reasons.append(
            "RECOVERY_ATTEMPT_NUMBER_UNVERIFIED"
        )

    if operation.previous_attempt_resolved is not True:

        reasons.append(
            "PREVIOUS_ATTEMPT_UNRESOLVED"
        )

    if reasons:

        return RecoveryEligibilityResult(
            **base,
            eligibility_status=(
                "TERMINAL"
                if terminal
                else "BLOCKED"
            ),
            block_reasons=list(
                dict.fromkeys(reasons)
            ),
            eligible_actions=[
                "STOP_RETRY"
                if terminal
                else "MANUAL_REVIEW"
            ],
        )

    # Import the existing engine only when inputs pass.

    from app.recovery.policy_loader import (
        require_linux_runtime,
    )

    require_linux_runtime()

    from app.recovery.context_builder import (
        build_context,
    )

    from app.recovery.safety_policy import (
        evaluate_safety,
    )

    from app.recovery.recovery_pipeline import (
        prepare_diagnosis_payload,
        build_payment_context,
    )

    from app.recovery.action_space import (
        RETRY_ACTIONS,
        CUSTOMER_INTERACTION_ACTIONS,
    )

    diagnosis = prepare_diagnosis_payload(
        deepcopy(
            prediction.diagnosis_payload
        )
    )

    operational_context = {
        **operation.model_dump(),
        "payment_status": "FAILED",
        "amount": payment.amount / 100.0,

        # Live authorization is not implemented.
        "retry_authorized": False,
        "gateway_retry_allowed": False,
        "customer_contact_allowed": False,
    }

    payment_context = RecoveryPaymentContext(
        **build_payment_context(
            prediction.input_features,
            operational_context,
            diagnosis,
        )
    )

    safety = evaluate_safety(
        diagnosis,
        operational_context,
    )

    context_result = build_context(
        payment_context.model_dump()
    )

    prohibited = (
        set(RETRY_ACTIONS)
        | set(CUSTOMER_INTERACTION_ACTIONS)
    )

    eligible_actions = safety[
        "eligible_actions"
    ]

    if (
        safety["automatic_payment_retry_allowed"]
        is not False
        or set(eligible_actions) & prohibited
    ):

        return RecoveryEligibilityResult(
            **base,
            eligibility_status="BLOCKED",
            block_reasons=[
                "UNSAFE_RECOVERY_ACTION"
            ],
            eligible_actions=[
                "MANUAL_REVIEW"
            ],
        )

    evaluation_allowed = (
        safety["routing_status"]
        == "RECOVERY_POLICY_EVALUATION"
    )

    terminal = (
        eligible_actions == ["STOP_RETRY"]
    )

    return RecoveryEligibilityResult(
        **base,
        eligibility_status=(
            "ELIGIBLE"
            if evaluation_allowed
            else "TERMINAL"
            if terminal
            else "BLOCKED"
        ),
        policy_evaluation_allowed=(
            evaluation_allowed
        ),
        block_reasons=(
            []
            if evaluation_allowed
            else [safety["routing_status"]]
        ),
        eligible_actions=eligible_actions,
        excluded_actions=safety[
            "excluded_actions"
        ],
        safety_routing_status=safety[
            "routing_status"
        ],
        diagnosis_payload=diagnosis,
        payment_context=payment_context,
        operational_context=operational_context,
        context=context_result["context"],
        context_key=context_result["context_key"],
    )