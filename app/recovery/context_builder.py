
"""Context generation for contextual payment recovery."""

import json
import math

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

import numpy as np

from app.core.constants import FAILURE_CAUSES

from app.recovery.safety_policy import (
    is_valid_attempt_number,
)


# Preserve the original recovery configuration
RECOVERY_CONTEXT_DIMENSIONS = (
    "failure_cause",
    "payment_method",
    "bank_reliability",
    "customer_reliability",
    "amount_bucket",
    "attempt_bucket",
)

RECOVERY_PAYMENT_METHODS = (
    "CARD",
    "NETBANKING",
    "UPI",
    "WALLET",
)

LOW_RELIABILITY_THRESHOLD = 0.50

HIGH_RELIABILITY_THRESHOLD = 0.85

LOW_AMOUNT_THRESHOLD = 651.87

HIGH_AMOUNT_THRESHOLD = 1832.58

UNKNOWN_PAYMENT_METHOD_BUCKET = "OTHER"

AMOUNT_THRESHOLD_SOURCE = "WARMUP_CONTEXTS_ONLY"

RELIABILITY_BUCKETS = frozenset({
    "LOW",
    "MEDIUM",
    "HIGH",
})

AMOUNT_BUCKETS = frozenset({
    "LOW",
    "MEDIUM",
    "HIGH",
})

ATTEMPT_BUCKETS = frozenset({
    "FIRST",
    "SUBSEQUENT",
})

REQUIRED_CONTEXT_FIELDS = (
    "predicted_cause",
    "payment_method",
    "amount",
    "bank_success_rate_1h",
    "customer_success_rate_30d",
    "attempt_number",
)

CONTEXT_CONFIGURATION = MappingProxyType({
    "context_dimensions": RECOVERY_CONTEXT_DIMENSIONS,
    "supported_payment_methods": RECOVERY_PAYMENT_METHODS,
    "low_reliability_threshold": LOW_RELIABILITY_THRESHOLD,
    "high_reliability_threshold": HIGH_RELIABILITY_THRESHOLD,
    "low_amount_threshold": LOW_AMOUNT_THRESHOLD,
    "high_amount_threshold": HIGH_AMOUNT_THRESHOLD,
    "amount_threshold_source": AMOUNT_THRESHOLD_SOURCE,
    "confidence_used_as_safety_gate": True,
    "unknown_payment_method_bucket": (
        UNKNOWN_PAYMENT_METHOD_BUCKET
    ),
    "outcome_features_used": False,
})


def get_context_configuration() -> dict[str, Any]:
    """Return an independent context configuration."""

    configuration = dict(CONTEXT_CONFIGURATION)

    configuration["context_dimensions"] = list(
        RECOVERY_CONTEXT_DIMENSIONS
    )

    configuration["supported_payment_methods"] = list(
        RECOVERY_PAYMENT_METHODS
    )

    return configuration


def validate_context_configuration() -> None:
    """Validate recovery context configuration."""

    if (
        len(RECOVERY_CONTEXT_DIMENSIONS) != 6
        or len(set(RECOVERY_CONTEXT_DIMENSIONS)) != 6
    ):
        raise ValueError(
            "Invalid recovery context dimensions."
        )

    if not (
        0
        < LOW_RELIABILITY_THRESHOLD
        < HIGH_RELIABILITY_THRESHOLD
        < 1
    ):
        raise ValueError(
            "Invalid reliability thresholds."
        )

    if not (
        math.isfinite(LOW_AMOUNT_THRESHOLD)
        and math.isfinite(HIGH_AMOUNT_THRESHOLD)
        and 0
        < LOW_AMOUNT_THRESHOLD
        < HIGH_AMOUNT_THRESHOLD
    ):
        raise ValueError(
            "Invalid amount thresholds."
        )

    if (
        len(RECOVERY_PAYMENT_METHODS) != 4
        or len(set(RECOVERY_PAYMENT_METHODS)) != 4
        or UNKNOWN_PAYMENT_METHOD_BUCKET
        in RECOVERY_PAYMENT_METHODS
    ):
        raise ValueError(
            "Invalid payment method configuration."
        )

    if AMOUNT_THRESHOLD_SOURCE != "WARMUP_CONTEXTS_ONLY":
        raise ValueError(
            "Invalid amount threshold source."
        )


def validate_context_number(
    value: Any,
    name: str,
) -> float:
    """Convert and validate a finite numerical value."""

    if isinstance(value, (bool, np.bool_)):
        raise ValueError(
            f"Invalid numerical value: {name}"
        )

    number = float(value)

    if not math.isfinite(number):
        raise ValueError(
            f"Non-finite context value: {name}"
        )

    return number


def normalize_failure_cause(
    failure_cause: Any,
) -> str:
    """Normalize and validate a failure cause."""

    if not isinstance(failure_cause, str):
        raise ValueError(
            "Unsupported failure cause."
        )

    normalized = failure_cause.strip().upper()

    if normalized not in FAILURE_CAUSES:
        raise ValueError(
            "Unsupported failure cause."
        )

    return normalized


def normalize_payment_method(
    payment_method: Any,
) -> str:
    """Normalize a payment method."""

    if not isinstance(payment_method, str):
        raise ValueError(
            "Payment method must be a string."
        )

    normalized = payment_method.strip().upper()

    if not normalized:
        raise ValueError(
            "Payment method cannot be empty."
        )

    if normalized not in RECOVERY_PAYMENT_METHODS:
        return UNKNOWN_PAYMENT_METHOD_BUCKET

    return normalized


def create_reliability_bucket(
    value: Any,
) -> str:
    """Categorize a bank or customer success rate."""

    reliability = validate_context_number(
        value,
        "reliability",
    )

    if not 0 <= reliability <= 1:
        raise ValueError(
            "Reliability must be between 0 and 1."
        )

    if reliability < LOW_RELIABILITY_THRESHOLD:
        return "LOW"

    if reliability < HIGH_RELIABILITY_THRESHOLD:
        return "MEDIUM"

    return "HIGH"


def create_amount_bucket(
    amount: Any,
) -> str:
    """Categorize a positive payment amount."""

    amount = validate_context_number(
        amount,
        "amount",
    )

    if amount <= 0:
        raise ValueError(
            "Payment amount must be positive."
        )

    if amount <= LOW_AMOUNT_THRESHOLD:
        return "LOW"

    if amount <= HIGH_AMOUNT_THRESHOLD:
        return "MEDIUM"

    return "HIGH"


def create_attempt_bucket(
    attempt_number: Any,
) -> str:
    """Categorize a valid recovery attempt."""

    if not is_valid_attempt_number(attempt_number):
        raise ValueError(
            "Invalid attempt number."
        )

    if attempt_number == 1:
        return "FIRST"

    return "SUBSEQUENT"


def validate_context(
    context: Mapping[str, Any],
) -> None:
    """Validate all generated context dimensions."""

    if not isinstance(context, Mapping):
        raise ValueError(
            "Recovery context must be a mapping."
        )

    if set(context) != set(
        RECOVERY_CONTEXT_DIMENSIONS
    ):
        raise ValueError(
            "Invalid recovery context dimensions."
        )

    allowed_values = {
        "failure_cause": FAILURE_CAUSES,
        "payment_method": (
            *RECOVERY_PAYMENT_METHODS,
            UNKNOWN_PAYMENT_METHOD_BUCKET,
        ),
        "bank_reliability": RELIABILITY_BUCKETS,
        "customer_reliability": RELIABILITY_BUCKETS,
        "amount_bucket": AMOUNT_BUCKETS,
        "attempt_bucket": ATTEMPT_BUCKETS,
    }

    for dimension in RECOVERY_CONTEXT_DIMENSIONS:

        value = context[dimension]

        if (
            not isinstance(value, str)
            or value not in allowed_values[dimension]
        ):
            raise ValueError(
                f"Invalid context value: {dimension}"
            )


def generate_context_key(
    context: Mapping[str, Any],
) -> str:
    """Generate a deterministic compact JSON key."""

    validate_context(context)

    ordered_values = [
        context[dimension]
        for dimension in RECOVERY_CONTEXT_DIMENSIONS
    ]

    return json.dumps(
        ordered_values,
        separators=(",", ":"),
        ensure_ascii=True,
    )


def build_context(
    payment_context: dict[str, Any],
) -> dict[str, Any]:
    """Build the standardized recovery context."""

    # Validate the input structure
    if not isinstance(payment_context, dict):
        raise ValueError(
            "Payment context must be a dictionary."
        )

    # Validate required input fields
    for field in REQUIRED_CONTEXT_FIELDS:

        if field not in payment_context:
            raise KeyError(field)

    # Normalize the failure cause
    failure_cause = normalize_failure_cause(
        payment_context["predicted_cause"]
    )

    # Normalize the payment method
    payment_method = normalize_payment_method(
        payment_context["payment_method"]
    )

    # Categorize payment reliability
    bank_reliability = create_reliability_bucket(
        payment_context["bank_success_rate_1h"]
    )

    customer_reliability = create_reliability_bucket(
        payment_context["customer_success_rate_30d"]
    )

    # Categorize payment amount
    amount_bucket = create_amount_bucket(
        payment_context["amount"]
    )

    # Categorize recovery attempt
    attempt_bucket = create_attempt_bucket(
        payment_context["attempt_number"]
    )

    # Construct the standardized context
    context = {
        "failure_cause": failure_cause,
        "payment_method": payment_method,
        "bank_reliability": bank_reliability,
        "customer_reliability": customer_reliability,
        "amount_bucket": amount_bucket,
        "attempt_bucket": attempt_bucket,
    }

    # Generate the deterministic context key
    context_key = generate_context_key(context)

    return {
        "context": context,
        "context_key": context_key,
    }


# Validate configuration during module initialization
validate_context_configuration()
