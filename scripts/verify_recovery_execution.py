"""Verify recovery execution coordination and safety."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import asyncio

from uuid import UUID, uuid4

from pydantic import ValidationError

from app.recovery.action_space import (
    RECOVERY_ACTIONS,
)

from app.recovery.payment_link_gateway import (
    SimulatedPaymentLinkGateway,
    DisabledRazorpayPaymentLinkGateway,
)

from app.schemas.recovery_execution_result import (
    RecoveryExecutionRequest,
    RecoveryExecutionSimulationRequest,
    RecoveryExecutionResult,
)

from app.services.recovery_execution_service import (
    recovery_execution_service,
    PAYMENT_LINK_ACTIONS,
)


passed = 0
failed = 0


def check(description, condition):

    global passed, failed

    if condition:

        passed += 1

        print(f"[PASSED] {description}")

    else:

        failed += 1

        print(f"[FAILED] {description}")


def expect_rejection(
    description,
    operation,
    expected_error=ValueError,
):

    try:

        operation()

    except expected_error:

        check(description, True)

    else:

        check(description, False)


def build_request(**overrides):

    values = {

        "decision_id": uuid4(),

        "payment_id": "pay_controlled_test",

        "order_id": "order_controlled_test",

        "selected_action": "IMMEDIATE_RETRY",

        "outstanding_amount_paise": 50000,

        "currency": "INR",

    }

    values.update(overrides)

    return RecoveryExecutionSimulationRequest(
        **values
    )


def verify_safety(result):

    flags = {

        "execution_mode": "SIMULATION_ONLY",

        "simulation_only": True,

        "recovery_blocked": True,

        "execution_authorized": False,

        "execution_performed": False,

        "gateway_called": False,

        "customer_contacted": False,

        "payment_link_created": False,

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


def verify_action_execution():

    print("\nRECOVERY ACTION EXECUTION")

    for action in RECOVERY_ACTIONS:

        print(f"\nACTION: {action}")

        gateway = SimulatedPaymentLinkGateway()

        request = build_request(

            selected_action=action,

            outstanding_amount_paise=(

                0

                if action == "STOP_RETRY"

                else 50000
            ),
        )

        result = recovery_execution_service.simulate(

            request=request,

            gateway=gateway,
        )

        expected_status = (

            "STOPPED"

            if action == "STOP_RETRY"

            else "MANUAL_REVIEW_REQUIRED"

            if action == "MANUAL_REVIEW"

            else "SIMULATED"
        )

        check(
            "Valid execution response",
            isinstance(result, RecoveryExecutionResult),
        )

        check(
            "Execution identifier available",
            isinstance(result.execution_id, UUID),
        )

        check(
            "Decision identity preserved",
            result.decision_id == request.decision_id,
        )

        check(
            "Payment identity preserved",
            result.payment_id == request.payment_id,
        )

        check(
            "Order identity preserved",
            result.order_id == request.order_id,
        )

        check(
            "Selected action preserved",
            result.selected_action == action,
        )

        check(
            "Effective action preserved",
            result.effective_action == action,
        )

        check(
            "Execution status correct",
            result.execution_status == expected_status,
        )

        check(
            "Outstanding amount preserved",
            result.outstanding_amount_paise
            == request.outstanding_amount_paise,
        )

        check(
            "Currency preserved",
            result.currency == "INR",
        )

        check(
            "Controlled simulation source",
            result.execution_source == "CONTROLLED_SIMULATION",
        )

        check(
            "Execution plan available",
            result.plan_id is not None,
        )

        check(
            "Operation available",
            bool(result.operation),
        )

        check(
            "Execution message available",
            bool(result.message),
        )

        check(
            "Execution latency valid",
            result.latency_ms >= 0,
        )

        check(
            "Timezone-aware timestamp",
            result.created_at.utcoffset() is not None,
        )

        check(
            "No database eligibility in simulation",
            result.eligibility is None,
        )

        check(
            "Block reasons available",
            bool(result.block_reasons),
        )

        check(
            "Payment link routing correct",
            (result.payment_link is not None)
            == (action in PAYMENT_LINK_ACTIONS),
        )

        check(
            "Simulated creation count correct",
            gateway.creation_count
            == int(action in PAYMENT_LINK_ACTIONS),
        )

        verify_safety(result)

        restored = RecoveryExecutionResult.model_validate_json(
            result.model_dump_json()
        )

        check(
            "JSON serialization round trip",
            restored == result,
        )


def verify_delayed_execution():

    print("\nDELAYED EXECUTION")

    for requested, expected in (

        (None, 15),

        (0, 15),

        (5, 15),

        (30, 30),

        (60, 60),

    ):

        result = recovery_execution_service.simulate(

            request=build_request(

                selected_action="DELAYED_RETRY",

                minimum_delay_minutes=requested,
            ),
        )

        check(
            f"Effective delay: {expected}",
            result.minimum_delay_minutes == expected,
        )

        check(
            "Execution schedule available",
            result.earliest_execution_at is not None,
        )

        check(
            "Schedule remains in the future",
            result.earliest_execution_at is not None
            and result.earliest_execution_at > result.created_at,
        )

        check(
            "Delayed action not executed",
            not result.execution_performed,
        )


def verify_duplicate_simulation():

    print("\nDUPLICATE SIMULATION PROTECTION")

    gateway = SimulatedPaymentLinkGateway()

    request = build_request()

    first = recovery_execution_service.simulate(

        request=request,

        gateway=gateway,
    )

    second = recovery_execution_service.simulate(

        request=request,

        gateway=gateway,
    )

    check(
        "Decision identity consistent",
        first.decision_id == second.decision_id,
    )

    check(
        "Recovery reference consistent",
        first.payment_link.reference_id
        == second.payment_link.reference_id,
    )

    check(
        "Simulated link identity consistent",
        first.payment_link.simulated_link_id
        == second.payment_link.simulated_link_id,
    )

    check(
        "Only one simulated link created",
        gateway.creation_count == 1,
    )

    check(
        "Separate execution evaluations identified",
        first.execution_id != second.execution_id,
    )

    check(
        "No actual payment link created",
        not first.payment_link_created
        and not second.payment_link_created,
    )


def verify_invalid_requests():

    print("\nINVALID EXECUTION REQUESTS")

    cases = (

        (
            "Unsupported action",
            {"selected_action": "UNKNOWN_ACTION"},
        ),

        (
            "Real payment identifier",
            {"payment_id": "pay_real_payment"},
        ),

        (
            "Real order identifier",
            {"order_id": "order_real_order"},
        ),

        (
            "Negative amount",
            {"outstanding_amount_paise": -1},
        ),

        (
            "Zero retry amount",
            {"outstanding_amount_paise": 0},
        ),

        (
            "Boolean amount",
            {"outstanding_amount_paise": True},
        ),

        (
            "String amount",
            {"outstanding_amount_paise": "50000"},
        ),

        (
            "Unsupported currency",
            {"currency": "USD"},
        ),

        (
            "Negative delay",
            {"minimum_delay_minutes": -1},
        ),

        (
            "Excessive delay",
            {"minimum_delay_minutes": 1441},
        ),

        (
            "Live execution",
            {"simulation_only": False},
        ),

        (
            "Caller authorization",
            {"execution_authorized": True},
        ),

        (
            "Unexpected field",
            {"unexpected": True},
        ),

        (
            "Nonzero controlled stop amount",
            {"selected_action": "STOP_RETRY"},
        ),

    )

    for name, overrides in cases:

        expect_rejection(

            f"{name} rejected",

            lambda: build_request(**overrides),

            ValidationError,
        )

    expect_rejection(

        "Invalid request object rejected",

        lambda: recovery_execution_service.simulate(
            request={}
        ),

        TypeError,
    )

    expect_rejection(

        "External gateway injection rejected",

        lambda: recovery_execution_service.simulate(

            request=build_request(),

            gateway=DisabledRazorpayPaymentLinkGateway(),
        ),

        TypeError,
    )

    expect_rejection(

        "Database caller authorization rejected",

        lambda: RecoveryExecutionRequest(

            decision_id=uuid4(),

            payment_id="pay_controlled_test",

            execution_authorized=True,
        ),

        ValidationError,
    )


def verify_result_protection():

    print("\nEXECUTION RESULT PROTECTION")

    result = recovery_execution_service.simulate(
        request=build_request()
    )

    unsafe_fields = {

        "simulation_only": False,

        "recovery_blocked": False,

        "execution_authorized": True,

        "execution_performed": True,

        "gateway_called": True,

        "customer_contacted": True,

        "payment_link_created": True,

        "automatic_payment_retry_allowed": True,

        "manual_review_required": False,

        "learning_allowed": True,

        "feedback_expected": True,

        "deployment_status": "APPROVED",

        "execution_mode": "LIVE",

    }

    for field, value in unsafe_fields.items():

        def validate():

            data = result.model_dump()

            data[field] = value

            RecoveryExecutionResult.model_validate(
                data
            )

        expect_rejection(

            f"Unsafe result {field} rejected",

            validate,

            ValidationError,
        )

    expect_rejection(

        "Missing database eligibility rejected",

        lambda: RecoveryExecutionResult.model_validate({

            **result.model_dump(),

            "execution_source": "DATABASE",
        }),

        ValidationError,
    )

    expect_rejection(

        "Missing block reasons rejected",

        lambda: RecoveryExecutionResult.model_validate({

            **result.model_dump(),

            "block_reasons": (),
        }),

        ValidationError,
    )


async def verify_database(
    payment_id,
    decision_id,
):

    from app.db.session import (
        AsyncSessionLocal,
        close_database_connection,
    )

    from app.core.exceptions import (
        ResourceNotFoundError,
    )

    print("\nDATABASE EXECUTION VERIFICATION")

    try:

        async with AsyncSessionLocal() as session:

            request = RecoveryExecutionRequest(

                decision_id=decision_id,

                payment_id=payment_id,
            )

            result = await (
                recovery_execution_service.execute_payment(

                    session,

                    request=request,
                )
            )

            check(
                "Valid database execution response",
                isinstance(result, RecoveryExecutionResult),
            )

            check(
                "Database execution source",
                result.execution_source == "DATABASE",
            )

            check(
                "Decision identity preserved",
                result.decision_id == decision_id,
            )

            check(
                "Payment identity preserved",
                result.payment_id == payment_id,
            )

            check(
                "Existing order preserved",
                result.order_id is not None,
            )

            check(
                "Database eligibility available",
                result.eligibility is not None,
            )

            check(
                "Terminal execution stopped",
                result.execution_status == "STOPPED",
            )

            check(
                "Selected action is STOP_RETRY",
                result.selected_action == "STOP_RETRY",
            )

            check(
                "Effective action is STOP_RETRY",
                result.effective_action == "STOP_RETRY",
            )

            check(
                "Zero outstanding balance",
                result.outstanding_amount_paise == 0,
            )

            check(
                "Termination operation selected",
                result.operation == "TERMINATE_RECOVERY",
            )

            check(
                "Execution plan available",
                result.plan_id is not None,
            )

            check(
                "No scheduled execution",
                result.earliest_execution_at is None,
            )

            check(
                "No payment link",
                result.payment_link is None,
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
                "External execution disabled",
                "EXTERNAL_EXECUTION_DISABLED"
                in result.block_reasons,
            )

            check(
                "Payment link creation disabled",
                "PAYMENT_LINK_CREATION_DISABLED"
                in result.block_reasons,
            )

            verify_safety(result)

            repeated = await (
                recovery_execution_service.execute_payment(

                    session,

                    request=request,
                )
            )

            check(
                "Repeated evaluation preserves decision",
                repeated.decision_id == result.decision_id,
            )

            check(
                "Repeated evaluation remains stopped",
                repeated.execution_status == "STOPPED",
            )

            check(
                "Repeated evaluation preserves safety reasons",
                repeated.block_reasons == result.block_reasons,
            )

            check(
                "Repeated evaluation performs no execution",
                not repeated.execution_performed,
            )

            try:

                await recovery_execution_service.execute_payment(

                    session,

                    request=RecoveryExecutionRequest(

                        decision_id=uuid4(),

                        payment_id=payment_id,
                    ),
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

                await recovery_execution_service.execute_payment(

                    session,

                    request=RecoveryExecutionRequest(

                        decision_id=decision_id,

                        payment_id=(
                            f"pay_missing_{uuid4().hex}"
                        ),
                    ),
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
                "No new database records",
                len(session.new) == 0,
            )

            check(
                "No modified database records",
                len(session.dirty) == 0,
            )

            check(
                "No deleted database records",
                len(session.deleted) == 0,
            )

            restored = RecoveryExecutionResult.model_validate_json(
                result.model_dump_json()
            )

            check(
                "Database result serialization round trip",
                restored == result,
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


def main():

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

    print("RECOVERY EXECUTION VERIFICATION")

    if args.mode in {"unit", "all"}:

        verify_action_execution()

        verify_delayed_execution()

        verify_duplicate_simulation()

        verify_invalid_requests()

        verify_result_protection()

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