"""Persist protected recovery execution results."""

import json

from datetime import datetime
from uuid import UUID

from sqlalchemy import select, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ResourceNotFoundError

from app.db.models.payment import Payment
from app.db.models.order import Order
from app.db.models.recovery_decision import RecoveryDecision
from app.db.models.recovery_execution import RecoveryExecution

from app.schemas.recovery_execution_result import (
    RecoveryExecutionResult,
)

from app.repositories.recovery_decision_repository import (
    validate_payment_id,
)


SAFETY_FLAGS = {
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


def validate_execution_payload(
    payload: dict,
) -> RecoveryExecutionResult:

    if not isinstance(payload, dict):
        raise ValueError("Invalid execution payload.")

    for key, expected in SAFETY_FLAGS.items():

        if payload.get(key) is not expected:
            if not (
                isinstance(expected, str)
                and payload.get(key) == expected
            ):
                raise ValueError(
                    f"Invalid execution safety flag: {key}"
                )

    result = RecoveryExecutionResult.model_validate_json(
        json.dumps(payload, allow_nan=False)
    )

    validate_payment_id(result.payment_id)

    if result.execution_source != "DATABASE":
        raise ValueError(
            "Controlled simulation cannot be persisted."
        )

    if result.execution_status not in {
        "BLOCKED",
        "STOPPED",
    }:
        raise ValueError("Invalid execution status.")

    if result.payment_link is not None:
        raise ValueError("Payment links cannot be persisted.")

    if result.minimum_delay_minutes != 0:
        raise ValueError("Execution scheduling is disabled.")

    if result.earliest_execution_at is not None:
        raise ValueError("Execution scheduling is disabled.")

    if not result.operation.strip():
        raise ValueError("Execution operation is required.")

    if not result.message.strip():
        raise ValueError("Execution message is required.")

    if (
        len(result.currency) != 3
        or not result.currency.isascii()
        or not result.currency.isalpha()
        or not result.currency.isupper()
    ):
        raise ValueError("Invalid execution currency.")

    if result.eligibility is None:
        raise ValueError("Execution eligibility is required.")

    if (
        result.selected_action
        != result.eligibility.selected_action
    ):
        raise ValueError("Selected action mismatch.")

    if (
        result.outstanding_amount_paise
        != result.eligibility.outstanding_amount_paise
    ):
        raise ValueError("Outstanding amount mismatch.")

    if result.currency != result.eligibility.currency:
        raise ValueError("Execution currency mismatch.")

    if result.order_id != result.eligibility.order_id:
        raise ValueError("Execution order mismatch.")

    if result.execution_status == "STOPPED":

        if (
            result.effective_action != "STOP_RETRY"
            or result.eligibility.eligibility_status
            != "TERMINAL"
        ):
            raise ValueError("Invalid stopped execution.")

    else:

        if result.effective_action != "MANUAL_REVIEW":
            raise ValueError("Invalid blocked execution.")

        if result.eligibility.eligibility_status == "TERMINAL":
            raise ValueError("Terminal execution must stop.")

    return result


def serialize_execution(
    execution: RecoveryExecution,
    *,
    payment_id: str,
) -> dict:

    payload = {}

    for column in RecoveryExecution.__table__.columns:

        value = getattr(execution, column.name)

        if isinstance(value, UUID):
            value = str(value)

        elif isinstance(value, datetime):
            value = value.isoformat()

        payload[column.name] = value

    payload["execution_id"] = payload.pop("id")

    payload["internal_payment_id"] = payload.pop(
        "payment_id"
    )

    payload["payment_id"] = payment_id

    payload["order_id"] = payload["eligibility"].get(
        "order_id"
    )

    validate_stored_execution(payload)

    return payload


def validate_stored_execution(payload: dict) -> None:

    if not isinstance(payload, dict):
        raise ValueError("Invalid stored execution.")

    UUID(payload["internal_payment_id"])

    updated_at = datetime.fromisoformat(
        payload["updated_at"]
    )

    if updated_at.utcoffset() is None:
        raise ValueError("Invalid update timestamp.")

    response = {
        key: value
        for key, value in payload.items()
        if key not in {
            "internal_payment_id",
            "updated_at",
        }
    }

    result = validate_execution_payload(response)

    if updated_at < result.created_at:
        raise ValueError("Invalid execution timestamps.")

    eligibility = payload["eligibility"]

    if eligibility["payment_id"] != result.payment_id:
        raise ValueError("Eligibility payment mismatch.")

    if UUID(eligibility["decision_id"]) != result.decision_id:
        raise ValueError("Eligibility decision mismatch.")
    
class RecoveryExecutionRepository:

    def __init__(self, session: AsyncSession):

        self.session = session

    async def get_by_id(
        self,
        execution_id: UUID,
    ) -> RecoveryExecution | None:

        return await self.session.get(
            RecoveryExecution,
            execution_id,
        )

    async def get_by_decision_id(
        self,
        decision_id: UUID,
    ) -> RecoveryExecution | None:

        statement = select(
            RecoveryExecution
        ).where(
            RecoveryExecution.decision_id == decision_id
        )

        result = await self.session.execute(statement)

        return result.scalar_one_or_none()

    async def get_by_payment_id(
        self,
        payment_id: UUID,
    ) -> RecoveryExecution | None:

        statement = select(
            RecoveryExecution
        ).where(
            RecoveryExecution.payment_id == payment_id
        )

        result = await self.session.execute(statement)

        return result.scalar_one_or_none()

    async def get_payload(
        self,
        *,
        payment_id: str,
    ) -> dict | None:

        validate_payment_id(payment_id)

        statement = (
            select(RecoveryExecution)
            .join(
                Payment,
                Payment.id == RecoveryExecution.payment_id,
            )
            .where(
                Payment.razorpay_payment_id == payment_id
            )
            .execution_options(populate_existing=True)
        )

        result = await self.session.execute(statement)

        execution = result.scalar_one_or_none()

        if execution is None:
            return None

        return serialize_execution(
            execution,
            payment_id=payment_id,
        )

    async def lock_context(
        self,
        *,
        payment_id: str,
        decision_id: UUID,
    ):

        validate_payment_id(payment_id)

        if not self.session.in_transaction():
            raise RuntimeError(
                "An active database transaction is required."
            )

        payment = await self.session.scalar(
            select(Payment)
            .where(
                Payment.razorpay_payment_id == payment_id
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        if payment is None:
            raise ResourceNotFoundError(
                "Payment record not found."
            )

        order = None

        if payment.order_id is not None:

            order = await self.session.scalar(
                select(Order)
                .where(Order.id == payment.order_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )

        decision = await self.session.scalar(
            select(RecoveryDecision)
            .where(
                RecoveryDecision.id == decision_id,
                RecoveryDecision.payment_id == payment.id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        if decision is None:
            raise ResourceNotFoundError(
                "Matching recovery decision not found."
            )

        return payment, order, decision

    async def save(
        self,
        *,
        payment_id: str,
        payload: dict,
    ) -> RecoveryExecution:

        result = validate_execution_payload(payload)

        if result.payment_id != payment_id:
            raise ValueError("Payment identifier mismatch.")

        payment, order, decision = await self.lock_context(
            payment_id=payment_id,
            decision_id=result.decision_id,
        )

        existing = await self.get_by_payment_id(
            payment.id
        )

        if existing is not None:

            if existing.decision_id != decision.id:
                raise ValueError("Existing decision mismatch.")

            return existing

        if result.selected_action != decision.selected_action:
            raise ValueError("Recovery decision action mismatch.")

        if result.currency != payment.currency:
            raise ValueError("Payment currency mismatch.")

        expected_order_id = (
            order.razorpay_order_id
            if order is not None
            else None
        )

        if result.order_id != expected_order_id:
            raise ValueError("Payment order mismatch.")

        expected_due = (
            order.amount_due
            if order is not None
            else None
        )

        if result.outstanding_amount_paise != expected_due:
            raise ValueError("Outstanding balance changed.")

        if result.eligibility.payment_id != payment.razorpay_payment_id:
            raise ValueError("Eligibility payment mismatch.")

        if result.eligibility.decision_id != decision.id:
            raise ValueError("Eligibility decision mismatch.")

        if decision.payment_id != payment.id:
            raise ValueError("Internal payment mismatch.")
        
        terminal = (
            payment.captured
            or payment.status in {
                "captured",
                "refunded",
                "cancelled",
                "recovered",
            }
            or (
                order is not None
                and (
                    order.status == "paid"
                    or order.amount_due == 0
                )
            )
        )

        if terminal and result.execution_status != "STOPPED":
            raise ValueError("Terminal payment must stop.")

        values = result.model_dump(mode="json")

        values.pop("execution_id")
        values.pop("order_id")
        values.pop("payment_id")

        values.update(
            id=result.execution_id,
            payment_id=payment.id,
            decision_id=decision.id,
            plan_id=result.plan_id,
            created_at=result.created_at,
            updated_at=result.created_at,
        )

        statement = (
            insert(RecoveryExecution)
            .values(**values)
            .on_conflict_do_nothing()
            .returning(RecoveryExecution.id)
        )

        inserted_id = (
            await self.session.execute(statement)
        ).scalar_one_or_none()

        if inserted_id is not None:

            execution = await self.get_by_id(inserted_id)

        else:

            execution = await self.get_by_payment_id(
                payment.id
            )

        if (
            execution is None
            or execution.decision_id != decision.id
        ):
            raise RuntimeError(
                "Recovery execution persistence failed."
            )

        return execution

    async def count_executions(
        self,
        *,
        execution_status: str | None = None,
    ) -> int:

        statement = select(
            func.count(RecoveryExecution.id)
        )

        if execution_status is not None:

            if execution_status not in {
                "BLOCKED",
                "STOPPED",
            }:
                raise ValueError("Invalid execution status.")

            statement = statement.where(
                RecoveryExecution.execution_status
                == execution_status
            )

        return int(
            await self.session.scalar(statement) or 0
        )

    async def list_executions(
        self,
        *,
        offset: int = 0,
        limit: int = 20,
        execution_status: str | None = None,
    ) -> list[dict]:

        if offset < 0 or not 1 <= limit <= 100:
            raise ValueError("Invalid pagination.")

        statement = (
            select(
                RecoveryExecution,
                Payment.razorpay_payment_id,
            )
            .join(
                Payment,
                Payment.id == RecoveryExecution.payment_id,
            )
        )

        if execution_status is not None:

            if execution_status not in {
                "BLOCKED",
                "STOPPED",
            }:
                raise ValueError("Invalid execution status.")

            statement = statement.where(
                RecoveryExecution.execution_status
                == execution_status
            )

        statement = (
            statement
            .order_by(
                RecoveryExecution.created_at.desc(),
                RecoveryExecution.id.desc(),
            )
            .offset(offset)
            .limit(limit)
        )

        rows = (
            await self.session.execute(statement)
        ).all()

        return [
            serialize_execution(
                execution,
                payment_id=payment_id,
            )
            for execution, payment_id in rows
        ]