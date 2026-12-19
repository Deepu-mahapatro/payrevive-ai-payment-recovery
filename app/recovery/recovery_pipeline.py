
"""Connect payment diagnosis with safe recovery recommendations."""

import logging
import math
import time

from copy import deepcopy
from typing import Any

from app.ml.diagnosis_pipeline import diagnose_payment

from app.recovery.posterior_state import (
    copy_policy_state,
    validate_policy_state,
)

from app.recovery.recovery_policy import (
    make_recovery_decision,
    create_recovery_fallback,
    validate_decision_identifier,
    validate_recovery_response,
)


logger = logging.getLogger(__name__)

CONFIDENCE_SOURCE = "CALIBRATED_MODEL_PIPELINE"

INTEGRATION_FAILURE_REASON = (
    "DIAGNOSIS_OR_RECOVERY_PIPELINE_FAILED"
)


class RecoveryPipelineError(ValueError):
    """Represent an invalid recovery integration operation."""


def validate_pipeline_inputs(
    payment_features: Any,
    operational_context: Any,
) -> None:
    """Validate the integration input containers."""

    if not isinstance(payment_features, dict):
        raise RecoveryPipelineError(
            "Payment features must be a dictionary."
        )

    if not isinstance(operational_context, dict):
        raise RecoveryPipelineError(
            "Operational context must be a dictionary."
        )


def prepare_diagnosis_payload(
    diagnosis_payload: dict[str, Any],
) -> dict[str, Any]:
    """Attach confidence provenance to the diagnosis."""

    if not isinstance(diagnosis_payload, dict):
        raise RecoveryPipelineError(
            "Invalid diagnosis payload."
        )

    diagnosis = deepcopy(diagnosis_payload)

    diagnosis["confidence_verified"] = (
        diagnosis.get("explanation_status") == "AVAILABLE"
    )

    diagnosis["confidence_source"] = CONFIDENCE_SOURCE

    return diagnosis


def build_payment_context(
    payment_features: dict[str, Any],
    operational_context: dict[str, Any],
    diagnosis_payload: dict[str, Any],
) -> dict[str, Any]:
    """Construct the recovery context from trusted sources."""

    return {
        "predicted_cause": diagnosis_payload.get(
            "predicted_cause"
        ),
        "payment_method": payment_features[
            "payment_method"
        ],
        "amount": operational_context[
            "amount"
        ],
        "bank_success_rate_1h": payment_features[
            "bank_success_rate_1h"
        ],
        "customer_success_rate_30d": payment_features[
            "customer_success_rate_30d"
        ],
        "attempt_number": operational_context[
            "attempt_number"
        ],
    }


def calculate_end_to_end_latency(
    start_time: float,
) -> float:
    """Calculate total pipeline latency in milliseconds."""

    return max(
        0.0,
        (time.perf_counter() - start_time) * 1000,
    )


def validate_integrated_response(
    response: dict[str, Any],
) -> None:
    """Validate the final diagnosis and recovery response."""

    validate_recovery_response(response)

    if "end_to_end_latency_ms" not in response:

        if (
            response["selection_method"] != "SAFE_FALLBACK"
            or response["reason"] != INTEGRATION_FAILURE_REASON
        ):
            raise RecoveryPipelineError(
                "Missing end-to-end latency."
            )

        return

    latency = response["end_to_end_latency_ms"]

    if (
        isinstance(latency, bool)
        or not isinstance(latency, (int, float))
        or not math.isfinite(latency)
        or latency < 0
    ):
        raise RecoveryPipelineError(
            "Invalid end-to-end latency."
        )

    if latency < response["latency_ms"]:
        raise RecoveryPipelineError(
            "Inconsistent pipeline latency."
        )

    diagnosis = response["diagnosis"]

    if diagnosis is None:

        if response["learning_allowed"] is True:
            raise RecoveryPipelineError(
                "Learning requires a valid diagnosis."
            )

        return

    if not isinstance(diagnosis, dict):
        raise RecoveryPipelineError(
            "Invalid integrated diagnosis."
        )

    if diagnosis.get("confidence_source") != CONFIDENCE_SOURCE:
        raise RecoveryPipelineError(
            "Invalid confidence source."
        )

    expected_verification = (
        diagnosis.get("explanation_status") == "AVAILABLE"
    )

    if (
        diagnosis.get("confidence_verified")
        is not expected_verification
    ):
        raise RecoveryPipelineError(
            "Invalid confidence verification."
        )

    if response["learning_allowed"] is True:

        if (
            diagnosis.get("confidence_verified") is not True
            or diagnosis.get("confidence_level") != "HIGH"
            or diagnosis.get("diagnosis_status") != "ACCEPTED"
            or diagnosis.get("recovery_policy_allowed") is not True
            or diagnosis.get("manual_review_required") is not False
        ):
            raise RecoveryPipelineError(
                "Diagnosis does not authorize recovery learning."
            )


def diagnose_and_recommend_recovery(
    payment_features: dict[str, Any],
    operational_context: dict[str, Any],
    policy_state: dict[str, Any],
    rng: Any,
    decision_id: str | None = None,
) -> dict[str, Any]:
    """Diagnose a payment failure and recommend safe recovery."""

    start_time = time.perf_counter()

    # Reject invalid state and duplicate identifiers.
    validate_policy_state(policy_state)

    decision_id = validate_decision_identifier(
        decision_id,
        policy_state,
    )

    try:

        validate_pipeline_inputs(
            payment_features,
            operational_context,
        )

        # Isolate caller-owned inputs.
        features = deepcopy(payment_features)
        operation = deepcopy(operational_context)

        diagnosis_payload = diagnose_payment(features)

        diagnosis_payload = prepare_diagnosis_payload(
            diagnosis_payload
        )

        payment_context = build_payment_context(
            features,
            operation,
            diagnosis_payload,
        )

        # Isolate learning state until integration succeeds.
        working_state = copy_policy_state(policy_state)

        recovery_payload = make_recovery_decision(
            diagnosis_payload=diagnosis_payload,
            payment_context=payment_context,
            operational_context=operation,
            policy_state=working_state,
            rng=rng,
            decision_id=decision_id,
        )

        recovery_payload["end_to_end_latency_ms"] = (
            calculate_end_to_end_latency(start_time)
        )

        validate_integrated_response(recovery_payload)

        validate_policy_state(working_state)

        # Commit only validated learning decisions.
        if recovery_payload["learning_allowed"] is True:
            policy_state.update(working_state)

        return recovery_payload

    except Exception as error:

        logger.warning(
            "Unified recovery pipeline failed safely: %s",
            type(error).__name__,
        )

        response = create_recovery_fallback(
            decision_id=decision_id,
            reason=INTEGRATION_FAILURE_REASON,
            start_time=start_time,
        )

        validate_integrated_response(response)

        return response
