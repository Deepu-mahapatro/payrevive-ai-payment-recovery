"""Track protected recovery outcomes from database records."""

from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    ResourceConflictError,
    ResourceNotFoundError,
)

from app.db.models.order import Order
from app.db.models.payment import Payment

from app.db.models.recovery_execution import (
    RecoveryExecution,
)

from app.schemas.outcome_classification import (
    OutcomeClassificationRequest,
)

from app.schemas.recovery_execution_result import (
    RecoveryExecutionResult,
)

from app.schemas.recovery_outcome import (
    OutcomeSource,
    RecoveryOutcomeRequest,
    RecoveryOutcomeResult,
)

from app.schemas.recovery_outcome_tracking import (
    RecoveryPaymentObservation,
    RecoveryOutcomeTrackingResult,
)

from app.services.outcome_classification_service import (
    outcome_classification_service,
)

from app.services.recovery_execution_query_service import (
    recovery_execution_query_service,
)


class RecoveryOutcomeTrackingService:

    @staticmethod
    def validate_request(
        request: RecoveryOutcomeRequest,
    ) -> RecoveryOutcomeRequest:

        if not isinstance(
            request,
            RecoveryOutcomeRequest,
        ):

            raise TypeError(
                "A validated outcome request is required."
            )

        return RecoveryOutcomeRequest.model_validate_json(
            request.model_dump_json()
        )

    @staticmethod
    def validate_execution_identity(
        *,
        request: RecoveryOutcomeRequest,
        execution: RecoveryExecutionResult,
    ) -> None:

        if execution.execution_source != "DATABASE":

            raise ResourceConflictError(
                "Only database executions can be tracked."
            )

        if execution.payment_id != request.payment_id:

            raise ResourceConflictError(
                "Recovery payment identity mismatch."
            )

        if execution.decision_id != request.decision_id:

            raise ResourceConflictError(
                "Recovery decision identity mismatch."
            )

        if execution.execution_id != request.execution_id:

            raise ResourceConflictError(
                "Recovery execution identity mismatch."
            )

        if execution.eligibility is None:

            raise ResourceConflictError(
                "Execution eligibility is unavailable."
            )

        if execution.execution_status not in (
            "STOPPED",
            "BLOCKED",
        ):

            raise ResourceConflictError(
                "Unsupported stored execution status."
            )

    @staticmethod
    def build_observation(
        *,
        payment: Payment,
        order: Order | None,
        observed_at: datetime,
    ) -> RecoveryPaymentObservation:

        if payment.order_id is not None and order is None:

            raise ResourceConflictError(
                "Associated order is unavailable."
            )

        if order is not None:

            if payment.order_id != order.id:

                raise ResourceConflictError(
                    "Payment and order identity mismatch."
                )

            if payment.currency != order.currency:

                raise ResourceConflictError(
                    "Payment and order currency mismatch."
                )

        return RecoveryPaymentObservation(
            payment_id=payment.razorpay_payment_id,

            order_id=(
                order.razorpay_order_id
                if order is not None
                else None
            ),

            payment_status=payment.status,

            order_status=(
                order.status
                if order is not None
                else None
            ),

            payment_amount_paise=payment.amount,

            order_amount_paise=(
                order.amount
                if order is not None
                else None
            ),

            order_amount_paid_paise=(
                order.amount_paid
                if order is not None
                else None
            ),

            order_amount_due_paise=(
                order.amount_due
                if order is not None
                else None
            ),

            payment_captured=payment.captured,

            order_attempts=(
                order.attempts
                if order is not None
                else None
            ),

            currency=payment.currency,

            payment_updated_at=payment.updated_at,

            order_updated_at=(
                order.updated_at
                if order is not None
                else None
            ),

            observed_at=observed_at,
        )

    def build_outcome(
        self,
        *,
        request: RecoveryOutcomeRequest,
        execution: RecoveryExecutionResult,
        observation: RecoveryPaymentObservation,
    ) -> RecoveryOutcomeTrackingResult:

        request = self.validate_request(request)

        execution = RecoveryExecutionResult.model_validate_json(
            execution.model_dump_json()
        )

        observation = (
            RecoveryPaymentObservation.model_validate_json(
                observation.model_dump_json()
            )
        )

        self.validate_execution_identity(
            request=request,
            execution=execution,
        )

        if observation.payment_id != execution.payment_id:

            raise ResourceConflictError(
                "Observation payment identity mismatch."
            )

        if observation.order_id != execution.order_id:

            raise ResourceConflictError(
                "Observation order identity mismatch."
            )

        if observation.currency != execution.currency:

            raise ResourceConflictError(
                "Observation currency mismatch."
            )

        if observation.observed_at < execution.created_at:

            raise ResourceConflictError(
                "Observation predates recovery execution."
            )

        classification = (
            outcome_classification_service.classify(
                request=OutcomeClassificationRequest(
                    outcome_source=OutcomeSource.DATABASE,

                    execution_status=(
                        execution.execution_status
                    ),

                    payment_status=(
                        observation.payment_status
                    ),

                    order_status=(
                        observation.order_status
                    ),

                    outstanding_amount_paise=(
                        observation.order_amount_due_paise
                    ),

                    simulation_only=(
                        execution.simulation_only
                    ),

                    execution_authorized=(
                        execution.execution_authorized
                    ),

                    execution_performed=(
                        execution.execution_performed
                    ),

                    learning_allowed=(
                        execution.learning_allowed
                    ),

                    feedback_expected=(
                        execution.feedback_expected
                    ),

                    deployment_status=(
                        execution.deployment_status
                    ),
                )
            )
        )

        outcome_id = uuid5(
            NAMESPACE_URL,
            (
                "payment-recovery:outcome:"
                f"{execution.execution_id}"
            ),
        )

        outcome = RecoveryOutcomeResult(
            outcome_id=outcome_id,

            payment_id=execution.payment_id,

            decision_id=execution.decision_id,

            execution_id=execution.execution_id,

            order_id=observation.order_id,

            selected_action=execution.selected_action,

            effective_action=execution.effective_action,

            outstanding_amount_paise=(
                observation.order_amount_due_paise
            ),

            currency=observation.currency,

            observed_at=observation.observed_at,

            **classification.model_dump(),
        )

        return RecoveryOutcomeTrackingResult(
            outcome=outcome,
            observation=observation,
        )

    async def track(
        self,
        session: AsyncSession,
        *,
        request: RecoveryOutcomeRequest,
    ) -> RecoveryOutcomeTrackingResult:

        request = self.validate_request(request)

        statement = (
            select(
                RecoveryExecution,
                Payment,
                Order,
            )
            .join(
                Payment,
                Payment.id
                == RecoveryExecution.payment_id,
            )
            .outerjoin(
                Order,
                Order.id == Payment.order_id,
            )
            .where(
                Payment.razorpay_payment_id
                == request.payment_id
            )
            .execution_options(
                populate_existing=True
            )
        )

        row = (
            await session.execute(statement)
        ).one_or_none()

        if row is None:

            raise ResourceNotFoundError(
                "Recovery execution was not found."
            )

        execution_record, payment, order = row

        execution = (
            recovery_execution_query_service.serialize_execution(
                execution_record,
                payment.razorpay_payment_id,
            )
        )

        self.validate_execution_identity(
            request=request,
            execution=execution,
        )

        observation = self.build_observation(
            payment=payment,
            order=order,
            observed_at=datetime.now(timezone.utc),
        )

        return self.build_outcome(
            request=request,
            execution=execution,
            observation=observation,
        )


recovery_outcome_tracking_service = (
    RecoveryOutcomeTrackingService()
)