"""Manage simulated payment links and database safety checks."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.execution_eligibility import (
    ExecutionEligibilityRequest,
)

from app.schemas.recovery_payment_link import (
    RecoveryPaymentLinkRequest,
    PaymentLinkSimulationRequest,
    RecoveryPaymentLinkResult,
)

from app.recovery.payment_link_gateway import (
    SimulatedPaymentLinkGateway,
    build_payment_link_payload,
    validate_simulated_response,
)

from app.services.recovery_execution_eligibility_service import (
    recovery_execution_eligibility_service,
)


class RecoveryPaymentLinkService:

    async def prepare_for_payment(
        self,
        session: AsyncSession,
        *,
        request: RecoveryPaymentLinkRequest,
    ) -> RecoveryPaymentLinkResult:

        if not isinstance(
            request,
            RecoveryPaymentLinkRequest,
        ):

            raise TypeError(
                "Invalid recovery payment link request."
            )

        request = (
            RecoveryPaymentLinkRequest.model_validate(
                request.model_dump()
            )
        )

        eligibility = await (
            recovery_execution_eligibility_service.evaluate(
                session,

                request=ExecutionEligibilityRequest(

                    decision_id=request.decision_id,

                    payment_id=request.payment_id,
                ),
            )
        )

        terminal = (
            eligibility.eligibility_status == "TERMINAL"
        )

        reasons = tuple(

            dict.fromkeys(

                (
                    *eligibility.block_reasons,

                    "PAYMENT_LINK_CREATION_DISABLED",
                )
            )
        )

        return RecoveryPaymentLinkResult(

            decision_id=eligibility.decision_id,

            payment_id=eligibility.payment_id,

            order_id=eligibility.order_id,

            outstanding_amount_paise=(
                eligibility.outstanding_amount_paise
            ),

            currency=eligibility.currency,

            selected_action=eligibility.selected_action,

            effective_action=eligibility.effective_action,

            status=(
                "STOPPED"
                if terminal
                else "BLOCKED"
            ),

            block_reasons=reasons,
        )

    def simulate(
        self,
        *,
        request: PaymentLinkSimulationRequest,
        gateway: SimulatedPaymentLinkGateway | None = None,
    ) -> RecoveryPaymentLinkResult:

        payload = build_payment_link_payload(
            request
        )

        if gateway is None:

            gateway = SimulatedPaymentLinkGateway()

        if type(gateway) is not SimulatedPaymentLinkGateway:

            raise TypeError(
                "Only the isolated simulated gateway "
                "is permitted."
            )

        response = gateway.create(payload)

        response = validate_simulated_response(
            payload,
            response,
        )

        return RecoveryPaymentLinkResult(

            decision_id=request.decision_id,

            payment_id=request.payment_id,

            order_id=request.order_id,

            outstanding_amount_paise=(
                request.amount_paise
            ),

            currency=request.currency,

            selected_action=request.selected_action,

            effective_action=request.selected_action,

            status="SIMULATED",

            reference_id=payload.reference_id,

            simulated_link_id=response.id,

            request_payload=payload,

            block_reasons=(
                "CONTROLLED_SIMULATION_ONLY",

                "LIVE_EXECUTION_DISABLED",

                "EXECUTION_NOT_AUTHORIZED",
            ),
        )


recovery_payment_link_service = (
    RecoveryPaymentLinkService()
)