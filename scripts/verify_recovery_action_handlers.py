"""Verify recovery execution configuration and action plans."""

import json
import sys

from uuid import uuid4

from pydantic import ValidationError

from app.recovery.action_space import (
    RECOVERY_ACTIONS,
    MAX_RETRY_ATTEMPTS,
    DELAYED_RETRY_MINUTES,
    get_action_configuration,
)

from app.recovery.execution_config import (
    EXECUTION_ACTION_CONFIG,
    EXECUTION_MODE,
    EXECUTION_MAX_RETRY_ATTEMPTS,
    EXECUTION_MINIMUM_DELAY_MINUTES,
    LIVE_EXECUTION_ENABLED,
    GATEWAY_OPERATIONS_ENABLED,
    AUTOMATIC_PAYMENT_RETRY_ENABLED,
    CUSTOMER_COMMUNICATION_ENABLED,
    EXECUTION_LEARNING_ENABLED,
    EXECUTION_FEEDBACK_ENABLED,
    validate_execution_configuration,
)

from app.recovery.action_handlers import (
    ACTION_HANDLERS,
    recovery_action_handlers,
    handle_stop_retry,
)

from app.schemas.recovery_execution import (
    RecoveryExecutionPlanRequest,
    RecoveryExecutionPlan,
)


passed = 0

failed = 0


def check(
    description: str,
    condition: bool,
) -> None:

    global passed, failed

    if condition:

        passed += 1

        print(f"[PASSED] {description}")

    else:

        failed += 1

        print(f"[FAILED] {description}")


def expect_rejection(
    description: str,
    operation,
) -> None:

    try:

        operation()

    except (
        ValidationError,
        ValueError,
        TypeError,
    ):

        check(description, True)

    else:

        check(description, False)


def build_request(
    action: str,
    **overrides,
) -> RecoveryExecutionPlanRequest:

    values = {
        "decision_id": uuid4(),
        "payment_id": "pay_controlled_test",
        "order_id": "order_controlled_test",
        "selected_action": action,
        "outstanding_amount_paise": 50000,
        "currency": "INR",
    }

    values.update(overrides)

    return RecoveryExecutionPlanRequest(**values)


def verify_configuration() -> None:

    print("\nEXECUTION CONFIGURATION")

    validate_execution_configuration()

    check(
        "Execution configuration validated",
        True,
    )

    check(
        "Eight recovery actions available",
        len(RECOVERY_ACTIONS) == 8,
    )

    check(
        "Execution configuration coverage",
        set(EXECUTION_ACTION_CONFIG)
        == set(RECOVERY_ACTIONS),
    )

    check(
        "Action handler coverage",
        set(ACTION_HANDLERS)
        == set(RECOVERY_ACTIONS),
    )

    check(
        "Simulation-only execution mode",
        EXECUTION_MODE == "SIMULATION_ONLY",
    )

    check(
        "Retry limit matches recovery policy",
        EXECUTION_MAX_RETRY_ATTEMPTS
        == MAX_RETRY_ATTEMPTS,
    )

    check(
        "Minimum delay matches recovery policy",
        EXECUTION_MINIMUM_DELAY_MINUTES
        == DELAYED_RETRY_MINUTES,
    )

    settings = {

        "Live execution disabled":
            LIVE_EXECUTION_ENABLED,

        "Gateway operations disabled":
            GATEWAY_OPERATIONS_ENABLED,

        "Automatic payment retry disabled":
            AUTOMATIC_PAYMENT_RETRY_ENABLED,

        "Customer communication disabled":
            CUSTOMER_COMMUNICATION_ENABLED,

        "Execution learning disabled":
            EXECUTION_LEARNING_ENABLED,

        "Execution feedback disabled":
            EXECUTION_FEEDBACK_ENABLED,

    }

    for description, value in settings.items():

        check(
            description,
            value is False,
        )


def verify_action_handlers() -> None:

    print("\nRECOVERY ACTION HANDLERS")

    safety_flags = {

        "simulation_only": True,

        "recovery_blocked": True,

        "execution_authorized": False,

        "execution_performed": False,

        "gateway_called": False,

        "customer_contacted": False,

        "automatic_payment_retry_allowed": False,

        "manual_review_required": True,

        "learning_allowed": False,

        "feedback_expected": False,

        "deployment_status": "NOT_APPROVED",

    }

    for action in RECOVERY_ACTIONS:

        print(f"\nACTION: {action}")

        request = build_request(action)

        plan = recovery_action_handlers.build_plan(
            request
        )

        configuration = get_action_configuration(
            action
        )

        expected_status = (
            "STOPPED"
            if action == "STOP_RETRY"
            else "MANUAL_REVIEW_REQUIRED"
            if action == "MANUAL_REVIEW"
            else "SIMULATED"
        )

        check(
            "Valid execution plan",
            isinstance(
                plan,
                RecoveryExecutionPlan,
            ),
        )

        check(
            "Action identity preserved",
            plan.selected_action == action,
        )

        check(
            "Decision identity preserved",
            plan.decision_id == request.decision_id,
        )

        check(
            "Payment identity preserved",
            plan.payment_id == request.payment_id,
        )

        check(
            "Order identity preserved",
            plan.order_id == request.order_id,
        )

        check(
            "Outstanding amount preserved",
            plan.outstanding_amount_paise
            == request.outstanding_amount_paise,
        )

        check(
            "Currency preserved",
            plan.currency == request.currency,
        )

        check(
            "Planning status valid",
            plan.planning_status == expected_status,
        )

        check(
            "Retry authorization requirement preserved",
            plan.requires_retry_authorization
            == configuration[
                "requires_retry_authorization"
            ],
        )

        check(
            "Customer interaction requirement preserved",
            plan.requires_customer_interaction
            == configuration[
                "requires_customer_interaction"
            ],
        )

        check(
            "Minimum delay preserved",
            plan.minimum_delay_minutes
            == configuration[
                "minimum_delay_minutes"
            ],
        )

        check(
            "Timezone-aware creation timestamp",
            plan.created_at.utcoffset() is not None,
        )

        check(
            "Execution message available",
            bool(plan.message.strip()),
        )

        for field, expected in safety_flags.items():

            check(
                f"Safety: {field}",
                getattr(plan, field) == expected,
            )

        restored = (
            RecoveryExecutionPlan.model_validate_json(
                plan.model_dump_json()
            )
        )

        check(
            "JSON serialization round trip",
            restored == plan,
        )


def verify_delayed_recovery() -> None:

    print("\nDELAYED RECOVERY")

    for requested_delay in (0, 15, 30, 60):

        request = build_request(
            "DELAYED_RETRY",
            minimum_delay_minutes=requested_delay,
        )

        plan = recovery_action_handlers.build_plan(
            request
        )

        expected_delay = max(
            DELAYED_RETRY_MINUTES,
            requested_delay,
        )

        check(
            f"Effective delay: {expected_delay} minutes",
            plan.minimum_delay_minutes
            == expected_delay,
        )

        check(
            "Delayed execution timestamp available",
            plan.earliest_execution_at is not None,
        )

        check(
            "Minimum delay satisfied",
            (
                plan.earliest_execution_at
                - plan.created_at
            ).total_seconds()
            >= expected_delay * 60,
        )


def verify_invalid_requests() -> None:

    print("\nINVALID REQUEST PROTECTION")

    invalid_values = (

        (
            "Unsupported action rejected",
            {"selected_action": "UNKNOWN_ACTION"},
        ),

        (
            "Invalid payment identifier rejected",
            {"payment_id": "invalid_payment"},
        ),

        (
            "Invalid order identifier rejected",
            {"order_id": "invalid_order"},
        ),

        (
            "Negative amount rejected",
            {"outstanding_amount_paise": -1},
        ),

        (
            "Unsupported currency rejected",
            {"currency": "USD"},
        ),

        (
            "Negative delay rejected",
            {"minimum_delay_minutes": -1},
        ),

        (
            "Live execution request rejected",
            {"simulation_only": False},
        ),

        (
            "Execution authorization rejected",
            {"execution_authorized": True},
        ),

        (
            "Automatic retry request rejected",
            {"automatic_payment_retry_allowed": True},
        ),

        (
            "Unexpected field rejected",
            {"unknown_field": True},
        ),

        (
            "Boolean amount rejected",
            {"outstanding_amount_paise": True},
        ),

        (
            "String amount rejected",
            {"outstanding_amount_paise": "50000"},
        ),

    )

    for description, overrides in invalid_values:

        expect_rejection(
            description,
            lambda values=overrides: build_request(
                "STOP_RETRY",
                **values,
            ),
        )

    expect_rejection(
        "Incorrect handler routing rejected",
        lambda: handle_stop_retry(
            build_request("IMMEDIATE_RETRY")
        ),
    )

    expect_rejection(
        "Invalid request object rejected",
        lambda: recovery_action_handlers.build_plan(
            {}
        ),
    )


def verify_terminal_plan() -> None:

    print("\nTERMINAL RECOVERY PLAN")

    request = build_request(
        "STOP_RETRY",
        outstanding_amount_paise=0,
    )

    plan = recovery_action_handlers.build_plan(
        request
    )

    check(
        "Terminal action stops recovery",
        plan.planning_status == "STOPPED",
    )

    check(
        "Zero outstanding amount preserved",
        plan.outstanding_amount_paise == 0,
    )

    check(
        "No execution timestamp",
        plan.earliest_execution_at is None,
    )

    check(
        "No gateway operation required",
        plan.requires_gateway_operation is False,
    )

    check(
        "No gateway operation performed",
        plan.gateway_called is False,
    )

    print(
        json.dumps(
            plan.model_dump(mode="json"),
            indent=4,
        )
    )


def verify_runtime_isolation() -> None:

    print("\nRUNTIME ISOLATION")

    protected_modules = (

        "razorpay",

        "xgboost",

        "shap",

        "app.ml.runtime",

        "app.recovery.runtime",

        "app.db.session",

        "app.cache.redis_client",

        "app.workers.celery_app",

    )

    for module in protected_modules:

        check(
            f"Protected module not imported: {module}",
            module not in sys.modules,
        )


def main() -> int:

    print("RECOVERY ACTION HANDLER VERIFICATION")

    verify_configuration()

    verify_action_handlers()

    verify_delayed_recovery()

    verify_invalid_requests()

    verify_terminal_plan()

    verify_runtime_isolation()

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