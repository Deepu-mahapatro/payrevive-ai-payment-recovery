"""Coordinate protected recovery execution planning."""

from datetime import datetime, timezone
from time import perf_counter
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.recovery_execution import (
    RecoveryExecutionPlanRequest,
)

from app.schemas.execution_eligibility import (
    ExecutionEligibilityRequest,
)

from app.schemas.recovery_payment_link import (
    RecoveryPaymentLinkRequest,
    PaymentLinkSimulationRequest,
)

from app.schemas.recovery_execution_result import (
    RecoveryExecutionRequest,
    RecoveryExecutionSimulationRequest,
    RecoveryExecutionResult,
)

from app.recovery.action_handlers import (
    recovery_action_handlers,
)

from app.recovery.payment_link_gateway import (
    SimulatedPaymentLinkGateway,
)

from app.services.recovery_execution_eligibility_service import (
    recovery_execution_eligibility_service,
)

from app.services.recovery_payment_link_service import (
    recovery_payment_link_service,
)


PAYMENT_LINK_ACTIONS = frozenset({

    "IMMEDIATE_RETRY",

    "DELAYED_RETRY",

    "REQUEST_REAUTHENTICATION",

    "REQUEST_CORRECTION",

})


class RecoveryExecutionService:

    async def execute_payment(
        self,
        session: AsyncSession,
        *,
        request: RecoveryExecutionRequest,
    ) -> RecoveryExecutionResult:

        started = perf_counter()

        if not isinstance(
            request,
            RecoveryExecutionRequest,
        ):

            raise TypeError(
                "Invalid recovery execution request."
            )

        request = RecoveryExecutionRequest.model_validate(
            request.model_dump()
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

        reasons = list(
            eligibility.block_reasons
        )

        plan = None

        # Never fabricate missing financial information.

        if (
            eligibility.outstanding_amount_paise is not None
            and eligibility.currency == "INR"
            and eligibility.order_id is not None
        ):

            plan_request = RecoveryExecutionPlanRequest(

                decision_id=eligibility.decision_id,

                payment_id=eligibility.payment_id,

                order_id=eligibility.order_id,

                selected_action=eligibility.effective_action,

                outstanding_amount_paise=(
                    eligibility.outstanding_amount_paise
                ),

                currency=eligibility.currency,

                minimum_delay_minutes=(
                    eligibility.minimum_delay_minutes
                ),
            )

            plan = recovery_action_handlers.build_plan(
                plan_request
            )

        else:

            reasons.append(
                "EXECUTION_PLAN_CONTEXT_INCOMPLETE"
            )

        # Database recovery remains blocked from external execution.

        reasons.extend((

            "EXTERNAL_EXECUTION_DISABLED",

            "PAYMENT_LINK_CREATION_DISABLED",

        ))

        operation = (

            plan.operation

            if plan is not None

            else (
                "TERMINATE_RECOVERY"
                if terminal
                else "MANUAL_REVIEW"
            )
        )

        return RecoveryExecutionResult(

            execution_id=uuid4(),

            decision_id=eligibility.decision_id,

            payment_id=eligibility.payment_id,

            order_id=eligibility.order_id,

            execution_source="DATABASE",

            execution_status=(
                "STOPPED"
                if terminal
                else "BLOCKED"
            ),

            selected_action=eligibility.selected_action,

            effective_action=eligibility.effective_action,

            outstanding_amount_paise=(
                eligibility.outstanding_amount_paise
            ),

            currency=eligibility.currency,

            operation=operation,

            minimum_delay_minutes=0,

            earliest_execution_at=None,

            eligibility=eligibility,

            payment_link=None,

            plan_id=(
                plan.plan_id
                if plan is not None
                else None
            ),

            block_reasons=tuple(
                dict.fromkeys(reasons)
            ),

            message=(

                "Recovery stopped. No external payment "
                "operation performed."

                if terminal

                else

                "Recovery execution blocked. "
                "Manual review required."
            ),

            latency_ms=(
                perf_counter() - started
            ) * 1000,

            created_at=datetime.now(timezone.utc),
        )

    def simulate(
        self,
        *,
        request: RecoveryExecutionSimulationRequest,
        gateway: SimulatedPaymentLinkGateway | None = None,
    ) -> RecoveryExecutionResult:

        started = perf_counter()

        if not isinstance(
            request,
            RecoveryExecutionSimulationRequest,
        ):

            raise TypeError(
                "Invalid controlled execution request."
            )

        request = (
            RecoveryExecutionSimulationRequest.model_validate(
                request.model_dump()
            )
        )

        if (
            gateway is not None
            and type(gateway) is not SimulatedPaymentLinkGateway
        ):

            raise TypeError(
                "Only the simulated gateway is permitted."
            )

        plan_request = RecoveryExecutionPlanRequest(

            decision_id=request.decision_id,

            payment_id=request.payment_id,

            order_id=request.order_id,

            selected_action=request.selected_action,

            outstanding_amount_paise=(
                request.outstanding_amount_paise
            ),

            currency=request.currency,

            minimum_delay_minutes=(
                request.minimum_delay_minutes
            ),
        )

        plan = recovery_action_handlers.build_plan(
            plan_request
        )

        payment_link = None

        if request.selected_action in PAYMENT_LINK_ACTIONS:

            payment_link = recovery_payment_link_service.simulate(

                request=PaymentLinkSimulationRequest(

                    decision_id=request.decision_id,

                    payment_id=request.payment_id,

                    order_id=request.order_id,

                    amount_paise=(
                        request.outstanding_amount_paise
                    ),

                    currency=request.currency,

                    selected_action=request.selected_action,
                ),

                gateway=gateway,
            )

        if request.selected_action == "STOP_RETRY":

            execution_status = "STOPPED"

        elif request.selected_action == "MANUAL_REVIEW":

            execution_status = "MANUAL_REVIEW_REQUIRED"

        else:

            execution_status = "SIMULATED"

        reasons = [

            "CONTROLLED_SIMULATION_ONLY",

            "LIVE_EXECUTION_DISABLED",

            "EXECUTION_NOT_AUTHORIZED",

            "DEPLOYMENT_NOT_APPROVED",

        ]

        if payment_link is not None:

            reasons.append(
                "PAYMENT_LINK_SIMULATION_ONLY"
            )

        if request.selected_action == "STOP_RETRY":

            reasons.append(
                "RECOVERY_TERMINATED"
            )

        if request.selected_action == "MANUAL_REVIEW":

            reasons.append(
                "MANUAL_REVIEW_REQUIRED"
            )

        return RecoveryExecutionResult(

            execution_id=uuid4(),

            decision_id=request.decision_id,

            payment_id=request.payment_id,

            order_id=request.order_id,

            execution_source="CONTROLLED_SIMULATION",

            execution_status=execution_status,

            selected_action=request.selected_action,

            effective_action=request.selected_action,

            outstanding_amount_paise=(
                request.outstanding_amount_paise
            ),

            currency=request.currency,

            operation=plan.operation,

            minimum_delay_minutes=(
                plan.minimum_delay_minutes
            ),

            earliest_execution_at=(
                plan.earliest_execution_at
            ),

            eligibility=None,

            payment_link=payment_link,

            plan_id=plan.plan_id,

            block_reasons=tuple(reasons),

            message=plan.message,

            latency_ms=(
                perf_counter() - started
            ) * 1000,

            created_at=datetime.now(timezone.utc),
        )


recovery_execution_service = (
    RecoveryExecutionService()
)