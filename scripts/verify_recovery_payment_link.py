"""Verify protected payment link preparation and simulation."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import asyncio

from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

from pydantic import ValidationError

from app.schemas.recovery_payment_link import (
    RecoveryPaymentLinkRequest,
    PaymentLinkSimulationRequest,
    RecoveryPaymentLinkResult,
    SimulatedPaymentLinkResponse,
)

from app.recovery.payment_link_gateway import (
    SimulatedPaymentLinkGateway,
    DisabledRazorpayPaymentLinkGateway,
    PaymentLinkGatewayDisabledError,
    PaymentLinkConflictError,
    build_payment_link_payload,
    validate_simulated_response,
)

from app.services.recovery_payment_link_service import (
    recovery_payment_link_service,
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

        "amount_paise": 50000,

        "currency": "INR",

        "selected_action": "IMMEDIATE_RETRY",

    }

    values.update(overrides)

    return PaymentLinkSimulationRequest(
        **values
    )


def verify_safety(result):

    expected = {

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

        "payment_link_id": None,

        "payment_link_url": None,

    }

    for field, value in expected.items():

        check(
            f"Safety: {field}",
            getattr(result, field) == value,
        )


def verify_payload():

    print("\nPAYMENT LINK PAYLOAD")

    request = build_request()

    payload = build_payment_link_payload(
        request
    )

    check(
        "Amount preserved",
        payload.amount == 50000,
    )

    check(
        "Currency preserved",
        payload.currency == "INR",
    )

    check(
        "Partial payments disabled",
        payload.accept_partial is False,
    )

    check(
        "SMS disabled",
        payload.notify.sms is False,
    )

    check(
        "Email disabled",
        payload.notify.email is False,
    )

    check(
        "Reminders disabled",
        payload.reminder_enable is False,
    )

    check(
        "Reference prefix valid",
        payload.reference_id.startswith("rec_"),
    )

    check(
        "Reference length valid",
        len(payload.reference_id) == 36,
    )

    check(
        "Decision identity preserved",
        payload.notes.recovery_decision_id
        == str(request.decision_id),
    )

    check(
        "Payment identity preserved",
        payload.notes.original_payment_id
        == request.payment_id,
    )

    check(
        "Order identity preserved",
        payload.notes.original_order_id
        == request.order_id,
    )

    repeated = build_payment_link_payload(
        request
    )

    check(
        "Deterministic payload",
        repeated == payload,
    )

    different = build_payment_link_payload(
        build_request()
    )

    check(
        "Different decision has different reference",
        different.reference_id
        != payload.reference_id,
    )

    print(
        payload.model_dump_json(indent=4)
    )


def verify_simulation():

    print("\nPAYMENT LINK SIMULATION")

    actions = (

        "IMMEDIATE_RETRY",

        "DELAYED_RETRY",

        "REQUEST_REAUTHENTICATION",

        "REQUEST_CORRECTION",

    )

    for action in actions:

        request = build_request(
            selected_action=action
        )

        gateway = SimulatedPaymentLinkGateway()

        result = recovery_payment_link_service.simulate(

            request=request,

            gateway=gateway,
        )

        check(
            f"{action}: simulated",
            result.status == "SIMULATED",
        )

        check(
            f"{action}: identity preserved",
            result.decision_id == request.decision_id,
        )

        check(
            f"{action}: amount preserved",
            result.outstanding_amount_paise
            == request.amount_paise,
        )

        check(
            f"{action}: action preserved",
            result.selected_action == action,
        )

        check(
            f"{action}: simulated link available",
            result.simulated_link_id.startswith(
                "plink_sim_"
            ),
        )

        check(
            f"{action}: one simulated creation",
            gateway.creation_count == 1,
        )

        verify_safety(result)

        restored = (
            RecoveryPaymentLinkResult.model_validate_json(
                result.model_dump_json()
            )
        )

        check(
            f"{action}: serialization round trip",
            restored == result,
        )


def verify_duplicates():

    print("\nDUPLICATE PROTECTION")

    gateway = SimulatedPaymentLinkGateway()

    request = build_request()

    payload = build_payment_link_payload(
        request
    )

    first = gateway.create(payload)

    second = gateway.create(payload)

    check(
        "Repeated request returns same link",
        first == second,
    )

    check(
        "Duplicate creation prevented",
        gateway.creation_count == 1,
    )

    with ThreadPoolExecutor(
        max_workers=8
    ) as executor:

        responses = list(

            executor.map(

                gateway.create,

                [payload] * 20,
            )
        )

    check(
        "Concurrent responses consistent",
        all(
            response == first
            for response in responses
        ),
    )

    check(
        "Concurrent duplicates prevented",
        gateway.creation_count == 1,
    )

    changed = build_request(

        decision_id=request.decision_id,

        payment_id=request.payment_id,

        order_id=request.order_id,

        amount_paise=60000,
    )

    changed_payload = build_payment_link_payload(
        changed
    )

    check(
        "Changed amount retains recovery identity",
        changed_payload.reference_id
        == payload.reference_id,
    )

    expect_rejection(

        "Conflicting amount rejected",

        lambda: gateway.create(
            changed_payload
        ),

        PaymentLinkConflictError,
    )

    check(
        "Original response preserved",
        gateway.create(payload) == first,
    )


def verify_invalid_requests():

    print("\nINVALID REQUEST PROTECTION")

    cases = (

        (
            "Zero amount",
            {"amount_paise": 0},
        ),

        (
            "Negative amount",
            {"amount_paise": -100},
        ),

        (
            "Below configured minimum",
            {"amount_paise": 99},
        ),

        (
            "Above configured maximum",
            {"amount_paise": 10000001},
        ),

        (
            "Boolean amount",
            {"amount_paise": True},
        ),

        (
            "String amount",
            {"amount_paise": "50000"},
        ),

        (
            "Floating point amount",
            {"amount_paise": 50000.0},
        ),

        (
            "Unsupported currency",
            {"currency": "USD"},
        ),

        (
            "Invalid payment ID",
            {"payment_id": "invalid"},
        ),

        (
            "Invalid order ID",
            {"order_id": "invalid"},
        ),

        (
            "Stop retry action",
            {"selected_action": "STOP_RETRY"},
        ),

        (
            "Manual review action",
            {"selected_action": "MANUAL_REVIEW"},
        ),

        (
            "Notification action",
            {"selected_action": "NOTIFY_CUSTOMER"},
        ),

        (
            "Merchant escalation",
            {"selected_action": "ESCALATE_MERCHANT"},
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

    )

    for name, overrides in cases:

        expect_rejection(

            f"{name} rejected",

            lambda: build_request(
                **overrides
            ),

            ValidationError,
        )


def verify_response_validation():

    print("\nGATEWAY RESPONSE VALIDATION")

    payload = build_payment_link_payload(
        build_request()
    )

    gateway = SimulatedPaymentLinkGateway()

    response = gateway.create(payload)

    check(
        "Valid gateway response accepted",
        validate_simulated_response(
            payload,
            response,
        ) == response,
    )

    cases = (

        (
            "Incorrect reference",
            {"reference_id": "rec_" + "a" * 32},
        ),

        (
            "Incorrect amount",
            {"amount": 60000},
        ),

        (
            "Incorrect link identity",
            {"id": "plink_sim_" + "a" * 32},
        ),

        (
            "Incorrect currency",
            {"currency": "USD"},
        ),

        (
            "Paid response",
            {"status": "paid"},
        ),

        (
            "Unexpected paid amount",
            {"amount_paid": 50000},
        ),

        (
            "Unexpected external URL",
            {"short_url": "https://example.com"},
        ),

    )

    for name, overrides in cases:

        values = response.model_dump()

        values.update(overrides)

        def validate():

            candidate = (
                SimulatedPaymentLinkResponse.model_validate(
                    values
                )
            )

            validate_simulated_response(
                payload,
                candidate,
            )

        expect_rejection(

            f"{name} rejected",

            validate,
        )


def verify_gateway_protection():

    print("\nEXTERNAL GATEWAY PROTECTION")

    request = build_request()

    payload = build_payment_link_payload(
        request
    )

    gateway = DisabledRazorpayPaymentLinkGateway()

    expect_rejection(

        "External gateway operation rejected",

        lambda: gateway.create(payload),

        PaymentLinkGatewayDisabledError,
    )

    expect_rejection(

        "External gateway injection rejected",

        lambda: recovery_payment_link_service.simulate(

            request=request,

            gateway=gateway,
        ),

        TypeError,
    )

    expect_rejection(

        "Invalid simulation request rejected",

        lambda: build_payment_link_payload({}),

        TypeError,
    )

    expect_rejection(

        "Invalid gateway payload rejected",

        lambda: SimulatedPaymentLinkGateway().create({}),

        TypeError,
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

    print("\nDATABASE PAYMENT LINK PROTECTION")

    try:

        async with AsyncSessionLocal() as session:

            request = RecoveryPaymentLinkRequest(

                decision_id=decision_id,

                payment_id=payment_id,
            )

            result = await (
                recovery_payment_link_service.prepare_for_payment(

                    session,

                    request=request,
                )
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
                "Terminal recovery stopped",
                result.status == "STOPPED",
            )

            check(
                "Stop retry action preserved",
                result.selected_action == "STOP_RETRY",
            )

            check(
                "Effective stop retry preserved",
                result.effective_action == "STOP_RETRY",
            )

            check(
                "Zero outstanding amount",
                result.outstanding_amount_paise == 0,
            )

            check(
                "No payment link payload",
                result.request_payload is None,
            )

            check(
                "No simulated link",
                result.simulated_link_id is None,
            )

            check(
                "No recovery reference",
                result.reference_id is None,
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
                "Payment link creation disabled",
                "PAYMENT_LINK_CREATION_DISABLED"
                in result.block_reasons,
            )

            verify_safety(result)

            repeated = await (
                recovery_payment_link_service.prepare_for_payment(

                    session,

                    request=request,
                )
            )

            check(
                "Repeated request consistent",
                repeated == result,
            )

            try:

                await (
                    recovery_payment_link_service.prepare_for_payment(

                        session,

                        request=RecoveryPaymentLinkRequest(

                            decision_id=uuid4(),

                            payment_id=payment_id,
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
                    recovery_payment_link_service.prepare_for_payment(

                        session,

                        request=RecoveryPaymentLinkRequest(

                            decision_id=decision_id,

                            payment_id=(
                                f"pay_missing_{uuid4().hex}"
                            ),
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

    print("RECOVERY PAYMENT LINK VERIFICATION")

    if args.mode in {"unit", "all"}:

        verify_payload()

        verify_simulation()

        verify_duplicates()

        verify_invalid_requests()

        verify_response_validation()

        verify_gateway_protection()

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