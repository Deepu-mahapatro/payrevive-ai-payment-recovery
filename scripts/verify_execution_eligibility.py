"""Verify recovery execution eligibility and safety protection."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import asyncio
import sys

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from pydantic import ValidationError

from app.schemas.execution_eligibility import (
    ExecutionEligibilityRequest,
    ExecutionEligibilitySnapshot,
    ExecutionEligibilityResult,
)

from app.recovery.execution_eligibility import (
    recovery_execution_eligibility,
    EXECUTION_SAFETY_FLAGS,
)


passed = 0
failed = 0


def check(description: str, condition: bool) -> None:

    global passed, failed

    if condition:

        passed += 1

        print(f"[PASSED] {description}")

    else:

        failed += 1

        print(f"[FAILED] {description}")


def expect_rejection(description, operation) -> None:

    try:

        operation()

    except (
        ValueError,
        TypeError,
        ValidationError,
    ):

        check(description, True)

    else:

        check(description, False)


def build_snapshot(
    **overrides,
) -> ExecutionEligibilitySnapshot:

    payment_uuid = uuid4()

    prediction_uuid = uuid4()

    values = {

        "decision_id": uuid4(),

        "payment_id": "pay_controlled_test",

        "internal_payment_id": payment_uuid,

        "decision_payment_id": payment_uuid,

        "order_id": "order_controlled_test",

        "prediction_id": prediction_uuid,

        "decision_prediction_id": prediction_uuid,

        "prediction_payment_id": payment_uuid,

        "payment_status": "failed",

        "payment_captured": False,

        "order_status": "attempted",

        "payment_amount_paise": 50000,

        "decision_amount_paise": 50000,

        "order_amount_paise": 50000,

        "outstanding_amount_paise": 50000,

        "decision_outstanding_amount_paise": 50000,

        "currency": "INR",

        "decision_currency": "INR",

        "order_currency": "INR",

        "order_attempts": 1,

        "diagnosis_status": "ACCEPTED",

        "diagnosis_confidence": 0.95,

        "predicted_cause": "NETWORK_TRANSIENT",

        "model_version": "1.0.0",

        "decision_diagnosis_status": "ACCEPTED",

        "decision_diagnosis_confidence": 0.95,

        "decision_predicted_cause": "NETWORK_TRANSIENT",

        "decision_model_version": "1.0.0",

        "decision_source": "DATABASE",

        "decision_status": "MANUAL_REVIEW_REQUIRED",

        "eligibility_status": "BLOCKED",

        "selection_method": "SAFETY_ROUTING",

        "selected_action": "MANUAL_REVIEW",

        "eligible_actions": ("MANUAL_REVIEW",),

        "minimum_delay_minutes": None,

        "decision_created_at": (
            datetime.now(timezone.utc)
            - timedelta(minutes=1)
        ),

        **EXECUTION_SAFETY_FLAGS,

    }

    values.update(overrides)

    return ExecutionEligibilitySnapshot(**values)


def evaluate(**overrides):

    return recovery_execution_eligibility.evaluate(
        build_snapshot(**overrides)
    )


def verify_safety(result) -> None:

    flags = {

        "internal_plan_allowed": True,

        "simulation_only": True,

        "recovery_blocked": True,

        "execution_authorized": False,

        "external_execution_allowed": False,

        "gateway_operation_allowed": False,

        "customer_contact_allowed": False,

        "automatic_payment_retry_allowed": False,

        "manual_review_required": True,

        "learning_allowed": False,

        "feedback_expected": False,

        "deployment_status": "NOT_APPROVED",

    }

    for field, expected in flags.items():

        check(
            f"Safety: {field}",
            getattr(result, field) == expected,
        )


def verify_baseline() -> None:

    print("\nBASELINE ELIGIBILITY")

    result = evaluate()

    check(
        "Valid eligibility response",
        isinstance(
            result,
            ExecutionEligibilityResult,
        ),
    )

    check(
        "Execution blocked",
        result.eligibility_status == "BLOCKED",
    )

    check(
        "Manual review selected",
        result.effective_action == "MANUAL_REVIEW",
    )

    check(
        "Decision compatible",
        result.decision_compatible,
    )

    check(
        "Diagnosis compatible",
        result.diagnosis_compatible,
    )

    check(
        "Retry limit not reached",
        not result.retry_limit_reached,
    )

    check(
        "Live execution disabled",
        "LIVE_EXECUTION_DISABLED"
        in result.block_reasons,
    )

    check(
        "Execution not authorized",
        "EXECUTION_NOT_AUTHORIZED"
        in result.block_reasons,
    )

    check(
        "Deployment not approved",
        "DEPLOYMENT_NOT_APPROVED"
        in result.block_reasons,
    )

    restored = (
        ExecutionEligibilityResult.model_validate_json(
            result.model_dump_json()
        )
    )

    check(
        "JSON serialization round trip",
        restored == result,
    )

    verify_safety(result)


def verify_terminal_states() -> None:

    print("\nTERMINAL PAYMENT PROTECTION")

    cases = (

        (
            "Captured payment",
            {
                "payment_status": "captured",
                "payment_captured": True,
            },
            "PAYMENT_ALREADY_TERMINAL",
        ),

        (
            "Refunded payment",
            {
                "payment_status": "refunded",
                "payment_captured": True,
            },
            "PAYMENT_ALREADY_TERMINAL",
        ),

        (
            "Captured flag",
            {"payment_captured": True},
            "PAYMENT_ALREADY_CAPTURED",
        ),

        (
            "Paid order",
            {"order_status": "paid"},
            "ORDER_ALREADY_PAID",
        ),

        (
            "Zero outstanding amount",
            {
                "outstanding_amount_paise": 0,
                "decision_outstanding_amount_paise": 0,
            },
            "NO_OUTSTANDING_AMOUNT",
        ),

        (
            "Stop recovery decision",
            {
                "decision_status": "STOP_RETRY",
                "eligibility_status": "TERMINAL",
                "selected_action": "STOP_RETRY",
                "eligible_actions": ("STOP_RETRY",),
            },
            "DECISION_STOP_RETRY",
        ),

    )

    for name, overrides, reason in cases:

        result = evaluate(**overrides)

        check(
            f"{name}: terminal",
            result.eligibility_status == "TERMINAL",
        )

        check(
            f"{name}: stop retry",
            result.effective_action == "STOP_RETRY",
        )

        check(
            f"{name}: block reason",
            reason in result.block_reasons,
        )

        check(
            f"{name}: execution disabled",
            result.external_execution_allowed is False,
        )


def verify_incompatible_decisions() -> None:

    print("\nDECISION COMPATIBILITY")

    cases = (

        (
            {"decision_payment_id": uuid4()},
            "DECISION_PAYMENT_MISMATCH",
        ),

        (
            {"decision_amount_paise": 40000},
            "DECISION_AMOUNT_MISMATCH",
        ),

        (
            {"decision_outstanding_amount_paise": 10000},
            "OUTSTANDING_AMOUNT_CHANGED",
        ),

        (
            {"decision_currency": "USD"},
            "DECISION_CURRENCY_MISMATCH",
        ),

        (
            {"order_currency": "USD"},
            "ORDER_CURRENCY_MISMATCH",
        ),

        (
            {"decision_source": "CONTROLLED_SIMULATION"},
            "UNTRUSTED_DECISION_SOURCE",
        ),

        (
            {"eligible_actions": ("STOP_RETRY",)},
            "INVALID_DECISION_ACTION",
        ),

        (
            {
                "eligible_actions": (
                    "MANUAL_REVIEW",
                    "MANUAL_REVIEW",
                )
            },
            "INVALID_DECISION_ACTION",
        ),

        (
            {"decision_status": "RECOVERY_RECOMMENDED"},
            "LIVE_RECOMMENDATION_NOT_APPROVED",
        ),

        (
            {"selection_method": "THOMPSON_SAMPLING"},
            "INVALID_SAFETY_ROUTING_DECISION",
        ),

        (
            {
                "decision_created_at": (
                    datetime.now(timezone.utc)
                    + timedelta(days=1)
                )
            },
            "INVALID_DECISION_TIMESTAMP",
        ),

        (
            {"outstanding_amount_paise": 60000},
            "INVALID_OUTSTANDING_AMOUNT",
        ),

        (
            {"order_amount_paise": 40000},
            "PAYMENT_EXCEEDS_ORDER_AMOUNT",
        ),

    )

    for overrides, reason in cases:

        result = evaluate(**overrides)

        check(
            f"{reason}: detected",
            reason in result.block_reasons,
        )

        check(
            f"{reason}: incompatible",
            not result.decision_compatible,
        )

        check(
            f"{reason}: execution disabled",
            not result.external_execution_allowed,
        )


def verify_diagnosis() -> None:

    print("\nDIAGNOSIS COMPATIBILITY")

    cases = (

        (
            {"prediction_id": None},
            "PREDICTION_NOT_AVAILABLE",
        ),

        (
            {"decision_prediction_id": uuid4()},
            "DECISION_PREDICTION_MISMATCH",
        ),

        (
            {"prediction_payment_id": uuid4()},
            "PREDICTION_PAYMENT_MISMATCH",
        ),

        (
            {"diagnosis_status": "BLOCKED"},
            "DIAGNOSIS_NOT_ACCEPTED",
        ),

        (
            {"diagnosis_confidence": 0.5},
            "INSUFFICIENT_DIAGNOSIS_CONFIDENCE",
        ),

        (
            {"diagnosis_confidence": None},
            "INSUFFICIENT_DIAGNOSIS_CONFIDENCE",
        ),

        (
            {"decision_model_version": "0.9.0"},
            "DIAGNOSIS_METADATA_CHANGED",
        ),

        (
            {"decision_predicted_cause": "BANK_DOWNTIME"},
            "DIAGNOSIS_METADATA_CHANGED",
        ),

        (
            {"decision_diagnosis_confidence": 0.85},
            "DIAGNOSIS_METADATA_CHANGED",
        ),

    )

    for overrides, reason in cases:

        result = evaluate(**overrides)

        check(
            f"{reason}: detected",
            reason in result.block_reasons,
        )

        check(
            f"{reason}: incompatible",
            not result.diagnosis_compatible,
        )

        check(
            f"{reason}: execution disabled",
            not result.external_execution_allowed,
        )


def verify_retry_limits() -> None:

    print("\nRETRY LIMIT PROTECTION")

    for attempts in (0, 1, 2, 3, 4, 10):

        result = evaluate(
            order_attempts=attempts,
        )

        expected = attempts >= 3

        check(
            f"Attempts {attempts}: limit status",
            result.retry_limit_reached == expected,
        )

        check(
            f"Attempts {attempts}: block reason",
            (
                "RETRY_LIMIT_REACHED"
                in result.block_reasons
            ) == expected,
        )

        check(
            f"Attempts {attempts}: no automatic retry",
            not result.automatic_payment_retry_allowed,
        )

    result = evaluate(order_attempts=None)

    check(
        "Unknown attempt count blocked",
        "ORDER_ATTEMPTS_UNKNOWN"
        in result.block_reasons,
    )

    check(
        "Unknown attempt count cannot authorize retry",
        not result.execution_authorized,
    )


def verify_unsafe_flags() -> None:

    print("\nAUTHORIZATION PROTECTION")

    for field, expected in (
        EXECUTION_SAFETY_FLAGS.items()
    ):

        unsafe_value = (
            not expected
            if isinstance(expected, bool)
            else "APPROVED"
        )

        result = evaluate(
            **{field: unsafe_value}
        )

        check(
            f"Unsafe {field}: detected",
            f"UNSAFE_DECISION_{field.upper()}"
            in result.block_reasons,
        )

        check(
            f"Unsafe {field}: incompatible",
            not result.decision_compatible,
        )

        check(
            f"Unsafe {field}: authorization denied",
            not result.execution_authorized,
        )

        check(
            f"Unsafe {field}: gateway blocked",
            not result.gateway_operation_allowed,
        )


def verify_external_actions() -> None:

    print("\nEXTERNAL ACTION PROTECTION")

    actions = (

        "IMMEDIATE_RETRY",

        "DELAYED_RETRY",

        "REQUEST_REAUTHENTICATION",

        "REQUEST_CORRECTION",

        "NOTIFY_CUSTOMER",

        "ESCALATE_MERCHANT",

    )

    for action in actions:

        result = evaluate(
            selected_action=action,
            eligible_actions=(action,),
            decision_status="RECOVERY_RECOMMENDED",
            eligibility_status="ELIGIBLE",
            selection_method="THOMPSON_SAMPLING",
        )

        check(
            f"{action}: manual review fallback",
            result.effective_action == "MANUAL_REVIEW",
        )

        check(
            f"{action}: incompatible decision",
            not result.decision_compatible,
        )

        check(
            f"{action}: external execution blocked",
            not result.external_execution_allowed,
        )

        check(
            f"{action}: gateway blocked",
            not result.gateway_operation_allowed,
        )

        check(
            f"{action}: customer contact blocked",
            not result.customer_contact_allowed,
        )


def verify_missing_context() -> None:

    print("\nMISSING CONTEXT PROTECTION")

    cases = (

        (
            {"order_id": None},
            "ORDER_NOT_AVAILABLE",
        ),

        (
            {"order_status": None},
            "ORDER_STATUS_NOT_AVAILABLE",
        ),

        (
            {"outstanding_amount_paise": None},
            "OUTSTANDING_AMOUNT_UNKNOWN",
        ),

        (
            {"payment_status": "authorized"},
            "PAYMENT_NOT_FAILED",
        ),

    )

    for overrides, reason in cases:

        result = evaluate(**overrides)

        check(
            f"{reason}: detected",
            reason in result.block_reasons,
        )

        check(
            f"{reason}: execution blocked",
            not result.external_execution_allowed,
        )


def verify_invalid_inputs() -> None:

    print("\nINVALID INPUT PROTECTION")

    expect_rejection(
        "Negative amount rejected",
        lambda: build_snapshot(
            payment_amount_paise=-1
        ),
    )

    expect_rejection(
        "Negative attempt count rejected",
        lambda: build_snapshot(
            order_attempts=-1
        ),
    )

    expect_rejection(
        "Boolean attempt count rejected",
        lambda: build_snapshot(
            order_attempts=True
        ),
    )

    expect_rejection(
        "Invalid confidence rejected",
        lambda: build_snapshot(
            diagnosis_confidence=1.5
        ),
    )

    expect_rejection(
        "Naive timestamp rejected",
        lambda: build_snapshot(
            decision_created_at=datetime.now()
        ),
    )

    expect_rejection(
        "Unsupported action rejected",
        lambda: build_snapshot(
            selected_action="UNKNOWN_ACTION"
        ),
    )

    expect_rejection(
        "Invalid request object rejected",
        lambda: (
            recovery_execution_eligibility.evaluate({})
        ),
    )

    expect_rejection(
        "Invalid payment identifier rejected",
        lambda: ExecutionEligibilityRequest(
            decision_id=uuid4(),
            payment_id="invalid_payment",
        ),
    )

    expect_rejection(
        "Caller-supplied authorization rejected",
        lambda: ExecutionEligibilityRequest(
            decision_id=uuid4(),
            payment_id="pay_controlled_test",
            execution_authorized=True,
        ),
    )

    expect_rejection(
        "Unknown snapshot field rejected",
        lambda: build_snapshot(
            unknown_field=True
        ),
    )


def verify_runtime_isolation() -> None:

    print("\nRUNTIME ISOLATION")

    modules = (

        "razorpay",

        "xgboost",

        "shap",

        "app.ml.runtime",

        "app.recovery.runtime",

        "app.db.session",

        "app.cache.redis_client",

        "app.workers.celery_app",

    )

    for module in modules:

        check(
            f"Protected module not imported: {module}",
            module not in sys.modules,
        )


async def verify_database(
    payment_id: str,
    decision_id: UUID,
) -> None:

    from app.db.session import (
        AsyncSessionLocal,
        close_database_connection,
    )

    from app.core.exceptions import ResourceNotFoundError

    from app.services.recovery_execution_eligibility_service import (
        recovery_execution_eligibility_service,
    )

    print("\nDATABASE ELIGIBILITY VERIFICATION")

    try:

        async with AsyncSessionLocal() as session:

            request = ExecutionEligibilityRequest(
                payment_id=payment_id,
                decision_id=decision_id,
            )

            result = await (
                recovery_execution_eligibility_service.evaluate(
                    session,
                    request=request,
                )
            )

            check(
                "Database eligibility response",
                isinstance(
                    result,
                    ExecutionEligibilityResult,
                ),
            )

            check(
                "Payment identity preserved",
                result.payment_id == payment_id,
            )

            check(
                "Decision identity preserved",
                result.decision_id == decision_id,
            )

            check(
                "Existing order available",
                result.order_id is not None,
            )

            check(
                "Existing prediction available",
                result.prediction_id is not None,
            )

            check(
                "Existing payment failed",
                result.payment_status == "failed",
            )

            check(
                "Existing order paid",
                result.order_status == "paid",
            )

            check(
                "Outstanding amount is zero",
                result.outstanding_amount_paise == 0,
            )

            check(
                "Existing diagnosis blocked",
                result.diagnosis_status == "BLOCKED",
            )

            check(
                "Stored stop decision preserved",
                result.selected_action == "STOP_RETRY",
            )

            check(
                "Effective action is stop retry",
                result.effective_action == "STOP_RETRY",
            )

            check(
                "Terminal eligibility",
                result.eligibility_status == "TERMINAL",
            )

            check(
                "Retry limit reached",
                result.retry_limit_reached,
            )

            check(
                "Paid order protection",
                "ORDER_ALREADY_PAID"
                in result.block_reasons,
            )

            check(
                "Zero balance protection",
                "NO_OUTSTANDING_AMOUNT"
                in result.block_reasons,
            )

            check(
                "Blocked diagnosis protection",
                "DIAGNOSIS_NOT_ACCEPTED"
                in result.block_reasons,
            )

            verify_safety(result)

            repeated = await (
                recovery_execution_eligibility_service.evaluate(
                    session,
                    request=request,
                )
            )

            check(
                "Repeated evaluation is consistent",
                result.model_dump(
                    exclude={"checked_at"}
                )
                == repeated.model_dump(
                    exclude={"checked_at"}
                ),
            )

            try:

                await (
                    recovery_execution_eligibility_service.evaluate(
                        session,
                        request=ExecutionEligibilityRequest(
                            payment_id=payment_id,
                            decision_id=uuid4(),
                        ),
                    )
                )

            except ResourceNotFoundError:

                check(
                    "Mismatched decision rejected",
                    True,
                )

            else:

                check(
                    "Mismatched decision rejected",
                    False,
                )

            try:

                await (
                    recovery_execution_eligibility_service.evaluate(
                        session,
                        request=ExecutionEligibilityRequest(
                            payment_id=(
                                f"pay_missing_{uuid4().hex}"
                            ),
                            decision_id=decision_id,
                        ),
                    )
                )

            except ResourceNotFoundError:

                check(
                    "Unknown payment rejected",
                    True,
                )

            else:

                check(
                    "Unknown payment rejected",
                    False,
                )

            check(
                "No new ORM records",
                len(session.new) == 0,
            )

            check(
                "No modified ORM records",
                len(session.dirty) == 0,
            )

            check(
                "No deleted ORM records",
                len(session.deleted) == 0,
            )

            print(
                result.model_dump_json(indent=4)
            )

            await session.rollback()

            check(
                "Read transaction closed",
                not session.in_transaction(),
            )

    finally:

        await close_database_connection()


def main() -> int:

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--mode",
        choices=("unit", "database", "all"),
        default="all",
    )

    parser.add_argument(
        "--payment-id",
        default=verification_payment_id(),
    )

    parser.add_argument(
        "--decision-id",
        type=UUID,
        default=UUID(
            "d6f6b05f-856d-4b69-9e42-dd620622e01c"
        ),
    )

    args = parser.parse_args()

    print("EXECUTION ELIGIBILITY VERIFICATION")

    if args.mode in {"unit", "all"}:

        verify_baseline()

        verify_terminal_states()

        verify_incompatible_decisions()

        verify_diagnosis()

        verify_retry_limits()

        verify_unsafe_flags()

        verify_external_actions()

        verify_missing_context()

        verify_invalid_inputs()

        verify_runtime_isolation()

    if args.mode in {"database", "all"}:

        asyncio.run(
            verify_database(
                args.payment_id,
                args.decision_id,
            )
        )

    print("\nVERIFICATION SUMMARY")

    print(f"Total checks: {passed + failed}")

    print(f"Passed: {passed}")

    print(f"Failed: {failed}")

    print("Skipped: 0")

    print(
        "Status: PASSED"
        if failed == 0
        else "Status: FAILED"
    )

    return 0 if failed == 0 else 1


if __name__ == "__main__":

    raise SystemExit(main())