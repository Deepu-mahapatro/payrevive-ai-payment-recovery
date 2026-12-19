"""Evaluate protected recovery execution eligibility."""

from datetime import datetime, timezone
from types import MappingProxyType

from app.recovery.execution_config import (
    EXECUTION_MAX_RETRY_ATTEMPTS,
    get_execution_action_config,
    validate_execution_configuration,
)

from app.schemas.execution_eligibility import (
    ExecutionEligibilitySnapshot,
    ExecutionEligibilityResult,
)


EXECUTION_SAFETY_FLAGS = MappingProxyType({

    "simulation_only": True,

    "recovery_blocked": True,

    "execution_authorized": False,

    "automatic_payment_retry_allowed": False,

    "manual_review_required": True,

    "learning_allowed": False,

    "feedback_expected": False,

    "deployment_status": "NOT_APPROVED",

})


class RecoveryExecutionEligibility:

    def evaluate(
        self,
        snapshot: ExecutionEligibilitySnapshot,
    ) -> ExecutionEligibilityResult:

        validate_execution_configuration()

        if not isinstance(
            snapshot,
            ExecutionEligibilitySnapshot,
        ):
            raise TypeError(
                "Invalid execution eligibility snapshot."
            )

        snapshot = (
            ExecutionEligibilitySnapshot.model_validate(
                snapshot.model_dump()
            )
        )

        reasons = []

        def add_reason(reason: str) -> None:

            if reason not in reasons:
                reasons.append(reason)

        checked_at = datetime.now(timezone.utc)

        configuration = get_execution_action_config(
            snapshot.selected_action
        )

        decision_compatible = True

        diagnosis_compatible = True

        terminal = False

        # Validate the current payment state.

        if snapshot.payment_status in {
            "captured",
            "refunded",
        }:

            terminal = True

            add_reason("PAYMENT_ALREADY_TERMINAL")

        if snapshot.payment_captured:

            terminal = True

            add_reason("PAYMENT_ALREADY_CAPTURED")

        if snapshot.payment_status != "failed":

            add_reason("PAYMENT_NOT_FAILED")

        # Validate the current order state.

        if snapshot.order_id is None:

            add_reason("ORDER_NOT_AVAILABLE")

        if snapshot.order_status is None:

            add_reason("ORDER_STATUS_NOT_AVAILABLE")

        elif snapshot.order_status == "paid":

            terminal = True

            add_reason("ORDER_ALREADY_PAID")

        if snapshot.outstanding_amount_paise is None:

            add_reason("OUTSTANDING_AMOUNT_UNKNOWN")

        elif snapshot.outstanding_amount_paise == 0:

            terminal = True

            add_reason("NO_OUTSTANDING_AMOUNT")

        if (
            snapshot.order_amount_paise is not None
            and snapshot.outstanding_amount_paise
            is not None
            and snapshot.outstanding_amount_paise
            > snapshot.order_amount_paise
        ):

            add_reason("INVALID_OUTSTANDING_AMOUNT")

            decision_compatible = False

        if (
            snapshot.order_amount_paise is not None
            and snapshot.payment_amount_paise
            > snapshot.order_amount_paise
        ):

            add_reason("PAYMENT_EXCEEDS_ORDER_AMOUNT")

            decision_compatible = False

        # Validate decision identity and financial information.

        if (
            snapshot.internal_payment_id
            != snapshot.decision_payment_id
        ):

            add_reason("DECISION_PAYMENT_MISMATCH")

            decision_compatible = False

        if (
            snapshot.payment_amount_paise
            != snapshot.decision_amount_paise
        ):

            add_reason("DECISION_AMOUNT_MISMATCH")

            decision_compatible = False

        if (
            snapshot.outstanding_amount_paise
            != snapshot.decision_outstanding_amount_paise
        ):

            add_reason("OUTSTANDING_AMOUNT_CHANGED")

            decision_compatible = False

        if (
            snapshot.currency != "INR"
            or snapshot.currency
            != snapshot.decision_currency
        ):

            add_reason("DECISION_CURRENCY_MISMATCH")

            decision_compatible = False

        if (
            snapshot.order_id is not None
            and snapshot.order_currency
            != snapshot.currency
        ):

            add_reason("ORDER_CURRENCY_MISMATCH")

            decision_compatible = False

        if snapshot.decision_source != "DATABASE":

            add_reason("UNTRUSTED_DECISION_SOURCE")

            decision_compatible = False

        if snapshot.decision_created_at > checked_at:

            add_reason("INVALID_DECISION_TIMESTAMP")

            decision_compatible = False

        if (
            snapshot.selected_action
            not in snapshot.eligible_actions
            or len(set(snapshot.eligible_actions))
            != len(snapshot.eligible_actions)
        ):

            add_reason("INVALID_DECISION_ACTION")

            decision_compatible = False

        # Preserve approved safety-routing decisions.

        if snapshot.decision_status == "STOP_RETRY":

            terminal = True

            add_reason("DECISION_STOP_RETRY")

            expected_action = "STOP_RETRY"

            expected_eligibility = "TERMINAL"

        elif snapshot.decision_status in {
            "MANUAL_REVIEW_REQUIRED",
            "DECISION_FAILED",
        }:

            expected_action = "MANUAL_REVIEW"

            expected_eligibility = "BLOCKED"

            add_reason("DECISION_REQUIRES_MANUAL_REVIEW")

        else:

            expected_action = None

            expected_eligibility = None

            add_reason("LIVE_RECOMMENDATION_NOT_APPROVED")

            decision_compatible = False

        if (
            snapshot.selected_action != expected_action
            or snapshot.eligibility_status
            != expected_eligibility
            or snapshot.eligible_actions
            != (expected_action,)
            or snapshot.selection_method
            != "SAFETY_ROUTING"
        ):

            add_reason("INVALID_SAFETY_ROUTING_DECISION")

            decision_compatible = False

        # Validate prediction identity and diagnosis state.

        if snapshot.prediction_id is None:

            add_reason("PREDICTION_NOT_AVAILABLE")

            diagnosis_compatible = False

        if (
            snapshot.prediction_id
            != snapshot.decision_prediction_id
        ):

            add_reason("DECISION_PREDICTION_MISMATCH")

            diagnosis_compatible = False

        if (
            snapshot.prediction_id is not None
            and snapshot.prediction_payment_id
            != snapshot.internal_payment_id
        ):

            add_reason("PREDICTION_PAYMENT_MISMATCH")

            diagnosis_compatible = False

        if snapshot.diagnosis_status != "ACCEPTED":

            add_reason("DIAGNOSIS_NOT_ACCEPTED")

            diagnosis_compatible = False

        if (
            snapshot.diagnosis_confidence is None
            or snapshot.diagnosis_confidence < 0.8
        ):

            add_reason("INSUFFICIENT_DIAGNOSIS_CONFIDENCE")

            diagnosis_compatible = False

        if (
            snapshot.diagnosis_status
            != snapshot.decision_diagnosis_status
            or snapshot.diagnosis_confidence
            != snapshot.decision_diagnosis_confidence
            or snapshot.predicted_cause
            != snapshot.decision_predicted_cause
            or snapshot.model_version
            != snapshot.decision_model_version
        ):

            add_reason("DIAGNOSIS_METADATA_CHANGED")

            diagnosis_compatible = False

        # Apply a conservative attempt-limit check.

        retry_limit_reached = (
            snapshot.order_attempts is not None
            and snapshot.order_attempts
            >= EXECUTION_MAX_RETRY_ATTEMPTS
        )

        if snapshot.order_attempts is None:

            add_reason("ORDER_ATTEMPTS_UNKNOWN")

        if retry_limit_reached:

            add_reason("RETRY_LIMIT_REACHED")

        # Reject unsafe decision flags.

        for field, expected in (
            EXECUTION_SAFETY_FLAGS.items()
        ):

            value = getattr(snapshot, field)

            valid = (
                value is expected
                if isinstance(expected, bool)
                else value == expected
            )

            if not valid:

                add_reason(
                    f"UNSAFE_DECISION_{field.upper()}"
                )

                decision_compatible = False

        if configuration.requires_retry_authorization:

            add_reason("RETRY_AUTHORIZATION_NOT_AVAILABLE")

        if configuration.requires_customer_interaction:

            add_reason("CUSTOMER_INTERACTION_NOT_AUTHORIZED")

        if configuration.requires_gateway_operation:

            add_reason("GATEWAY_OPERATION_NOT_AUTHORIZED")

        add_reason("LIVE_EXECUTION_DISABLED")

        add_reason("EXECUTION_NOT_AUTHORIZED")

        add_reason("DEPLOYMENT_NOT_APPROVED")

        effective_action = (
            "STOP_RETRY"
            if terminal
            else "MANUAL_REVIEW"
        )

        effective_configuration = (
            get_execution_action_config(
                effective_action
            )
        )

        return ExecutionEligibilityResult(
            decision_id=snapshot.decision_id,
            payment_id=snapshot.payment_id,
            order_id=snapshot.order_id,
            prediction_id=snapshot.prediction_id,
            payment_status=snapshot.payment_status,
            order_status=snapshot.order_status,
            diagnosis_status=snapshot.diagnosis_status,
            decision_status=snapshot.decision_status,
            selected_action=snapshot.selected_action,
            effective_action=effective_action,
            eligibility_status=(
                "TERMINAL"
                if terminal
                else "BLOCKED"
            ),
            outstanding_amount_paise=(
                snapshot.outstanding_amount_paise
            ),
            currency=snapshot.currency,
            order_attempts=snapshot.order_attempts,
            retry_limit=EXECUTION_MAX_RETRY_ATTEMPTS,
            retry_limit_reached=retry_limit_reached,
            decision_compatible=decision_compatible,
            diagnosis_compatible=diagnosis_compatible,
            requires_retry_authorization=(
                configuration.requires_retry_authorization
            ),
            requires_customer_interaction=(
                configuration.requires_customer_interaction
            ),
            requires_gateway_operation=(
                configuration.requires_gateway_operation
            ),
            minimum_delay_minutes=(
                effective_configuration.minimum_delay_minutes
            ),
            block_reasons=tuple(reasons),
            checked_at=checked_at,
        )


recovery_execution_eligibility = (
    RecoveryExecutionEligibility()
)