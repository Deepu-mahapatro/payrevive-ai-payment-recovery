"""Evaluate recovery execution using current database records."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ResourceNotFoundError

from app.db.models import (
    Payment,
    Order,
    Prediction,
    RecoveryDecision,
)

from app.schemas.execution_eligibility import (
    ExecutionEligibilityRequest,
    ExecutionEligibilitySnapshot,
    ExecutionEligibilityResult,
)

from app.recovery.execution_eligibility import (
    recovery_execution_eligibility,
)


class RecoveryExecutionEligibilityService:

    async def evaluate(
        self,
        session: AsyncSession,
        *,
        request: ExecutionEligibilityRequest,
    ) -> ExecutionEligibilityResult:

        if not isinstance(
            request,
            ExecutionEligibilityRequest,
        ):
            raise TypeError(
                "Invalid execution eligibility request."
            )

        request = (
            ExecutionEligibilityRequest.model_validate(
                request.model_dump()
            )
        )

        statement = (
            select(
                Payment,
                Order,
                Prediction,
                RecoveryDecision,
            )
            .select_from(Payment)
            .outerjoin(
                Order,
                Order.id == Payment.order_id,
            )
            .outerjoin(
                Prediction,
                Prediction.payment_id == Payment.id,
            )
            .outerjoin(
                RecoveryDecision,
                RecoveryDecision.payment_id == Payment.id,
            )
            .where(
                Payment.razorpay_payment_id
                == request.payment_id
            )
            .execution_options(
                populate_existing=True
            )
        )

        result = await session.execute(statement)

        row = result.one_or_none()

        if row is None:

            raise ResourceNotFoundError(
                "Payment record not found."
            )

        payment, order, prediction, decision = row

        if decision is None:

            raise ResourceNotFoundError(
                "Recovery decision not found."
            )

        if decision.id != request.decision_id:

            raise ResourceNotFoundError(
                "Matching recovery decision not found."
            )

        snapshot = ExecutionEligibilitySnapshot(

            decision_id=decision.id,

            payment_id=payment.razorpay_payment_id,

            internal_payment_id=payment.id,

            decision_payment_id=decision.payment_id,

            order_id=(
                order.razorpay_order_id
                if order is not None
                else None
            ),

            prediction_id=(
                prediction.id
                if prediction is not None
                else None
            ),

            decision_prediction_id=decision.prediction_id,

            prediction_payment_id=(
                prediction.payment_id
                if prediction is not None
                else None
            ),

            payment_status=payment.status,

            payment_captured=payment.captured,

            order_status=(
                order.status
                if order is not None
                else None
            ),

            payment_amount_paise=payment.amount,

            decision_amount_paise=(
                decision.payment_amount_paise
            ),

            order_amount_paise=(
                order.amount
                if order is not None
                else None
            ),

            outstanding_amount_paise=(
                order.amount_due
                if order is not None
                else None
            ),

            decision_outstanding_amount_paise=(
                decision.outstanding_amount_paise
            ),

            currency=payment.currency,

            decision_currency=decision.currency,

            order_currency=(
                order.currency
                if order is not None
                else None
            ),

            order_attempts=(
                order.attempts
                if order is not None
                else None
            ),

            diagnosis_status=(
                prediction.diagnosis_status
                if prediction is not None
                else None
            ),

            diagnosis_confidence=(
                prediction.confidence
                if prediction is not None
                else None
            ),

            predicted_cause=(
                prediction.predicted_cause
                if prediction is not None
                else None
            ),

            model_version=(
                prediction.model_version
                if prediction is not None
                else None
            ),

            decision_diagnosis_status=(
                decision.diagnosis_status
            ),

            decision_diagnosis_confidence=(
                decision.diagnosis_confidence
            ),

            decision_predicted_cause=(
                decision.predicted_cause
            ),

            decision_model_version=(
                decision.model_version
            ),

            decision_source=decision.decision_source,

            decision_status=decision.decision_status,

            eligibility_status=decision.eligibility_status,

            selection_method=decision.selection_method,

            selected_action=decision.selected_action,

            eligible_actions=tuple(
                decision.eligible_actions
            ),

            minimum_delay_minutes=(
                decision.minimum_delay_minutes
            ),

            simulation_only=decision.simulation_only,

            recovery_blocked=decision.recovery_blocked,

            execution_authorized=(
                decision.execution_authorized
            ),

            automatic_payment_retry_allowed=(
                decision.automatic_payment_retry_allowed
            ),

            manual_review_required=(
                decision.manual_review_required
            ),

            learning_allowed=decision.learning_allowed,

            feedback_expected=decision.feedback_expected,

            deployment_status=decision.deployment_status,

            decision_created_at=decision.created_at,
        )

        return recovery_execution_eligibility.evaluate(
            snapshot
        )


recovery_execution_eligibility_service = (
    RecoveryExecutionEligibilityService()
)