"""Restricted automatic recovery policy for Test Mode."""

from dataclasses import dataclass
from math import isfinite
from app.recovery.automatic.config import MIN_CONFIDENCE


POLICY_VERSION = "test-recovery-1.0"

ACTION_SPACE = {
    "NETWORK_TRANSIENT": (
        "CREATE_PAYMENT_LINK",
        "SCHEDULE_PAYMENT_LINK",
    ),
    "BANK_DOWNTIME": (
        "SCHEDULE_PAYMENT_LINK",
        "REQUEST_ALTERNATIVE_METHOD",
    ),
    "AUTH_TIMEOUT": (
        "REQUEST_REAUTHENTICATION",
        "CREATE_PAYMENT_LINK",
    ),
    "INSUFFICIENT_FUNDS": (
        "SCHEDULE_PAYMENT_LINK",
        "REQUEST_ALTERNATIVE_METHOD",
    ),
    "WRONG_CREDENTIALS": (
        "REQUEST_REAUTHENTICATION",
    ),
    "MERCHANT_ERROR": (
        "ESCALATE_MERCHANT",
    ),
    "PERMANENT_DECLINE": (
        "STOP_RETRY",
    ),
}


@dataclass(frozen=True)
class RecoveryContext:
    environment: str
    payment_status: str
    order_status: str
    currency: str
    outstanding_amount_paise: int
    predicted_cause: str
    confidence: float
    workspace_authorized: bool
    automatic_test_enabled: bool
    attempt_count: int = 0


def eligible_actions(context: RecoveryContext) -> tuple[str, ...]:

    if context.environment != "TEST":
        return ("MANUAL_REVIEW",)

    if not context.workspace_authorized:
        return ("MANUAL_REVIEW",)

    if not context.automatic_test_enabled:
        return ("MANUAL_REVIEW",)

    if (
        context.order_status.lower() == "paid"
        or context.outstanding_amount_paise == 0
    ):
        return ("STOP_RETRY",)

    if context.payment_status.lower() != "failed":
        return ("MANUAL_REVIEW",)

    if context.order_status.lower() not in {
        "created", "attempted"
    }:
        return ("MANUAL_REVIEW",)

    if context.currency != "INR":
        return ("MANUAL_REVIEW",)

    if not 0 < context.outstanding_amount_paise <= 1000000:
        return ("MANUAL_REVIEW",)

    if context.attempt_count >= 1:
        return ("STOP_RETRY",)

    if (
        not isfinite(context.confidence)
        or not MIN_CONFIDENCE <= context.confidence <= 1.0
    ):
        return ("MANUAL_REVIEW",)

    return ACTION_SPACE.get(
        context.predicted_cause,
        ("MANUAL_REVIEW",),
    )
