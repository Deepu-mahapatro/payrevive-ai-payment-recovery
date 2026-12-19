"""Persist protected recovery reward evaluations."""

import json

from uuid import UUID, NAMESPACE_URL, uuid5

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ResourceConflictError
from app.core.feedback_policy import FEEDBACK_SCHEMA_VERSION

from app.db.models.recovery_outcome import RecoveryOutcome
from app.db.models.recovery_feedback import RecoveryFeedback

from app.schemas.recovery_outcome import RecoveryOutcomeResult
from app.schemas.recovery_reward import RecoveryRewardResult


IDENTITY_FIELDS = (
    "outcome_id",
    "execution_id",
    "decision_id",
    "payment_id",
    "selected_action",
    "effective_action",
    "outcome_source",
    "outcome_status",
)


def validate_reward_identity(
    *,
    outcome: RecoveryOutcomeResult,
    reward: RecoveryRewardResult,
) -> None:

    outcome = RecoveryOutcomeResult.model_validate_json(
        outcome.model_dump_json()
    )

    reward = RecoveryRewardResult.model_validate_json(
        reward.model_dump_json()
    )

    for field in IDENTITY_FIELDS:

        if getattr(outcome, field) != getattr(reward, field):

            raise ResourceConflictError(
                f"Reward identity mismatch: {field}"
            )

    if outcome.outcome_source != "DATABASE":
        raise ValueError("Simulated rewards cannot be persisted.")

    if outcome.outcome_status not in {"BLOCKED", "STOPPED"}:
        raise ValueError("Unsupported persisted outcome.")

    if outcome.outcome_verified:
        raise ValueError("Verified recovery is unavailable.")

    expected_id = uuid5(
        NAMESPACE_URL,
        f"payment-recovery:reward:{outcome.outcome_id}",
    )

    if reward.reward_id != expected_id:
        raise ValueError("Invalid reward identifier.")

    if reward.calculated_at < outcome.observed_at:
        raise ValueError("Reward predates outcome observation.")

    if not set(outcome.reasons).issubset(reward.reasons):
        raise ValueError("Outcome reasons are missing.")


def serialize_feedback(
    record: RecoveryFeedback,
    *,
    outcome: RecoveryOutcomeResult,
) -> RecoveryRewardResult:

    if record.outcome_id != outcome.outcome_id:
        raise ResourceConflictError(
            "Stored feedback outcome mismatch."
        )

    if record.schema_version != FEEDBACK_SCHEMA_VERSION:
        raise ValueError("Unsupported feedback schema version.")

    payload = {
        field: outcome.model_dump(mode="json")[field]
        for field in IDENTITY_FIELDS
    }

    payload["reward_id"] = str(record.id)

    excluded = {
        "id",
        "outcome_id",
        "schema_version",
        "created_at",
        "updated_at",
    }

    for column in RecoveryFeedback.__table__.columns:

        if column.name not in excluded:

            value = getattr(record, column.name)

            if column.name == "calculated_at":
                value = value.isoformat()

            payload[column.name] = value

    reward = RecoveryRewardResult.model_validate_json(
        json.dumps(payload, allow_nan=False)
    )

    validate_reward_identity(
        outcome=outcome,
        reward=reward,
    )

    return reward


class RecoveryFeedbackRepository:

    def __init__(self, session: AsyncSession):

        self.session = session

    async def get_by_id(
        self,
        feedback_id: UUID,
    ) -> RecoveryFeedback | None:

        return await self.session.get(
            RecoveryFeedback,
            feedback_id,
        )

    async def get_by_outcome_id(
        self,
        outcome_id: UUID,
    ) -> RecoveryFeedback | None:

        return await self.session.scalar(
            select(RecoveryFeedback)
            .where(
                RecoveryFeedback.outcome_id == outcome_id
            )
            .execution_options(populate_existing=True)
        )

    async def get_reward(
        self,
        *,
        outcome: RecoveryOutcomeResult,
    ) -> RecoveryRewardResult | None:

        record = await self.get_by_outcome_id(
            outcome.outcome_id
        )

        if record is None:
            return None

        return serialize_feedback(
            record,
            outcome=outcome,
        )

    async def save(
        self,
        *,
        outcome: RecoveryOutcomeResult,
        reward: RecoveryRewardResult,
    ) -> tuple[RecoveryFeedback, bool]:

        if not self.session.in_transaction():
            raise RuntimeError(
                "An active database transaction is required."
            )

        validate_reward_identity(
            outcome=outcome,
            reward=reward,
        )

        stored_outcome = await self.session.scalar(
            select(RecoveryOutcome)
            .where(
                RecoveryOutcome.id == outcome.outcome_id
            )
            .with_for_update()
        )

        if stored_outcome is None:
            raise ResourceConflictError(
                "Persisted outcome is required."
            )

        from app.repositories.recovery_outcome_repository import (
            serialize_outcome,
        )

        stored_tracking = serialize_outcome(
            stored_outcome,
            payment_id=outcome.payment_id,
        )

        if stored_tracking.outcome != outcome:
            raise ResourceConflictError(
                "Reward must reference the stored outcome."
            )

        existing = await self.get_by_outcome_id(
            outcome.outcome_id
        )

        if existing is not None:

            serialize_feedback(
                existing,
                outcome=outcome,
            )

            return existing, False

        values = reward.model_dump(mode="json")

        for field in IDENTITY_FIELDS:
            values.pop(field)

        values.pop("reward_id")

        values.update(
            id=reward.reward_id,
            outcome_id=outcome.outcome_id,
            calculated_at=reward.calculated_at,
            schema_version=FEEDBACK_SCHEMA_VERSION,
        )

        record = RecoveryFeedback(**values)

        self.session.add(record)

        await self.session.flush()

        return record, True

    async def count_feedback(self) -> int:

        return int(
            await self.session.scalar(
                select(func.count(RecoveryFeedback.id))
            ) or 0
        )