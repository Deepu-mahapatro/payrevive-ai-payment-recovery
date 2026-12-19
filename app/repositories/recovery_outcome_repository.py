"""Persist protected recovery outcome records."""

import json

from uuid import UUID, NAMESPACE_URL, uuid5

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ResourceConflictError

from app.db.models.payment import Payment
from app.db.models.recovery_execution import RecoveryExecution
from app.db.models.recovery_outcome import RecoveryOutcome

from app.schemas.recovery_outcome_tracking import (
    RecoveryOutcomeTrackingResult,
)

from app.repositories.recovery_execution_repository import (
    validate_payment_id,
)


def validate_tracking_payload(
    tracking: RecoveryOutcomeTrackingResult,
) -> RecoveryOutcomeTrackingResult:

    tracking = RecoveryOutcomeTrackingResult.model_validate_json(
        tracking.model_dump_json()
    )

    outcome = tracking.outcome

    if outcome.outcome_source != "DATABASE":
        raise ValueError("Only database outcomes can be persisted.")

    if outcome.outcome_status not in {"BLOCKED", "STOPPED"}:
        raise ValueError("Unsupported stored outcome status.")

    if outcome.outcome_verified:
        raise ValueError("Verified recovery is unavailable.")

    expected_id = uuid5(
        NAMESPACE_URL,
        f"payment-recovery:outcome:{outcome.execution_id}",
    )

    if outcome.outcome_id != expected_id:
        raise ValueError("Invalid outcome identifier.")

    return tracking


def serialize_outcome(
    record: RecoveryOutcome,
    *,
    payment_id: str,
) -> RecoveryOutcomeTrackingResult:

    observation = record.observation

    payload = {
        "outcome_id": str(record.id),
        "payment_id": payment_id,
        "decision_id": str(record.decision_id),
        "execution_id": str(record.execution_id),
        "order_id": observation.get("order_id"),
    }

    excluded = {
        "id",
        "payment_id",
        "decision_id",
        "execution_id",
        "observation",
        "created_at",
        "updated_at",
    }

    for column in RecoveryOutcome.__table__.columns:

        if column.name not in excluded:

            value = getattr(record, column.name)

            if column.name == "observed_at":
                value = value.isoformat()

            payload[column.name] = value

    tracking = RecoveryOutcomeTrackingResult.model_validate_json(
        json.dumps(
            {
                "outcome": payload,
                "observation": observation,
            },
            allow_nan=False,
        )
    )

    return validate_tracking_payload(tracking)


class RecoveryOutcomeRepository:

    def __init__(self, session: AsyncSession):

        self.session = session

    async def get_by_id(
        self,
        outcome_id: UUID,
    ) -> RecoveryOutcome | None:

        return await self.session.get(
            RecoveryOutcome,
            outcome_id,
        )

    async def get_by_execution_id(
        self,
        execution_id: UUID,
    ) -> RecoveryOutcome | None:

        return await self.session.scalar(
            select(RecoveryOutcome).where(
                RecoveryOutcome.execution_id == execution_id
            )
        )

    async def get_by_payment_id(
        self,
        payment_id: UUID,
    ) -> RecoveryOutcome | None:

        return await self.session.scalar(
            select(RecoveryOutcome).where(
                RecoveryOutcome.payment_id == payment_id
            )
        )

    async def get_tracking(
        self,
        *,
        payment_id: str,
    ) -> RecoveryOutcomeTrackingResult | None:

        validate_payment_id(payment_id)

        statement = (
            select(
                RecoveryOutcome,
                RecoveryExecution,
            )
            .join(
                Payment,
                Payment.id == RecoveryOutcome.payment_id,
            )
            .join(
                RecoveryExecution,
                RecoveryExecution.id
                == RecoveryOutcome.execution_id,
            )
            .where(
                Payment.razorpay_payment_id == payment_id
            )
            .execution_options(populate_existing=True)
        )

        row = (
            await self.session.execute(statement)
        ).one_or_none()

        if row is None:
            return None

        record, execution = row

        if (
            record.payment_id != execution.payment_id
            or record.decision_id != execution.decision_id
            or record.selected_action != execution.selected_action
            or record.effective_action != execution.effective_action
            or record.currency != execution.currency
        ):
            raise ResourceConflictError(
                "Stored outcome identity mismatch."
            )

        return serialize_outcome(
            record,
            payment_id=payment_id,
        )

    async def save(
        self,
        *,
        tracking: RecoveryOutcomeTrackingResult,
    ) -> tuple[RecoveryOutcome, bool]:

        if not self.session.in_transaction():
            raise RuntimeError(
                "An active database transaction is required."
            )

        tracking = validate_tracking_payload(tracking)

        outcome = tracking.outcome

        payment = await self.session.scalar(
            select(Payment)
            .where(
                Payment.razorpay_payment_id == outcome.payment_id
            )
            .with_for_update()
        )

        if payment is None:
            raise ResourceConflictError(
                "Matching payment is unavailable."
            )

        execution = await self.session.scalar(
            select(RecoveryExecution)
            .where(
                RecoveryExecution.id == outcome.execution_id,
                RecoveryExecution.payment_id == payment.id,
                RecoveryExecution.decision_id == outcome.decision_id,
            )
            .with_for_update()
        )

        if execution is None:
            raise ResourceConflictError(
                "Matching execution is unavailable."
            )

        if (
            execution.selected_action != outcome.selected_action
            or execution.effective_action != outcome.effective_action
            or execution.currency != outcome.currency
            or outcome.observed_at < execution.created_at
        ):
            raise ResourceConflictError(
                "Outcome and execution mismatch."
            )

        existing = await self.get_by_payment_id(payment.id)

        if existing is not None:

            if (
                existing.id != outcome.outcome_id
                or existing.execution_id != outcome.execution_id
                or existing.decision_id != outcome.decision_id
            ):
                raise ResourceConflictError(
                    "Existing outcome identity mismatch."
                )

            return existing, False

        values = outcome.model_dump(mode="json")

        for field in (
            "outcome_id",
            "payment_id",
            "order_id",
        ):
            values.pop(field)

        values.update(
            id=outcome.outcome_id,
            payment_id=payment.id,
            execution_id=outcome.execution_id,
            decision_id=outcome.decision_id,
            observed_at=outcome.observed_at,
            observation=tracking.observation.model_dump(
                mode="json"
            ),
        )

        record = RecoveryOutcome(**values)

        self.session.add(record)

        await self.session.flush()

        return record, True

    async def count_outcomes(self) -> int:

        return int(
            await self.session.scalar(
                select(func.count(RecoveryOutcome.id))
            ) or 0
        )