"""Persist and cache protected recovery outcomes and feedback."""
import logging
from uuid import UUID
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.exceptions import ResourceConflictError, ResourceNotFoundError
from app.db.session import AsyncSessionLocal
from app.cache.recovery_feedback_cache import recovery_feedback_cache, validate_feedback_payload
from app.repositories.recovery_execution_repository import RecoveryExecutionRepository, validate_payment_id
from app.repositories.recovery_outcome_repository import RecoveryOutcomeRepository, serialize_outcome
from app.repositories.recovery_feedback_repository import RecoveryFeedbackRepository, serialize_feedback
from app.schemas.recovery_outcome import RecoveryOutcomeRequest
from app.services.recovery_outcome_tracking_service import recovery_outcome_tracking_service
from app.services.recovery_reward_service import recovery_reward_service

logger = logging.getLogger(__name__)


class RecoveryFeedbackStorageService:
    """Coordinate database transactions and best-effort Redis caching."""

    @staticmethod
    def build_payload(*, tracking, reward) -> dict:
        payload = {
            "outcome": tracking.outcome.model_dump(mode="json"),
            "observation": tracking.observation.model_dump(mode="json"),
            "feedback": reward.model_dump(mode="json"),
        }
        validate_feedback_payload(payment_id=tracking.outcome.payment_id, payload=payload)
        return payload

    async def _read_database_feedback(self, session: AsyncSession, *, payment_id: str) -> dict | None:
        validate_payment_id(payment_id)
        tracking = await RecoveryOutcomeRepository(session).get_tracking(payment_id=payment_id)
        if tracking is None:
            return None
        reward = await RecoveryFeedbackRepository(session).get_reward(outcome=tracking.outcome)
        if reward is None:
            raise ResourceConflictError("Stored outcome has no matching feedback.")
        return self.build_payload(tracking=tracking, reward=reward)

    async def persist_in_transaction(self, session: AsyncSession, *, payment_id: str, decision_id: UUID, execution_id: UUID) -> dict:
        validate_payment_id(payment_id)
        if not session.in_transaction():
            raise RuntimeError("An active database transaction is required.")
        request = RecoveryOutcomeRequest(payment_id=payment_id, decision_id=decision_id, execution_id=execution_id)
        executions = RecoveryExecutionRepository(session)
        outcomes = RecoveryOutcomeRepository(session)
        feedbacks = RecoveryFeedbackRepository(session)
        # Serialize requests for the same payment using database locks.
        payment, _, _ = await executions.lock_context(payment_id=payment_id, decision_id=decision_id)
        execution = await executions.get_by_payment_id(payment.id)
        if execution is None:
            raise ResourceNotFoundError("Recovery execution was not found.")
        if execution.id != execution_id or execution.decision_id != decision_id or execution.payment_id != payment.id:
            raise ResourceConflictError("Recovery execution identity mismatch.")
        # Preserve original identifiers and timestamps on repeated requests.
        existing = await self._read_database_feedback(session, payment_id=payment_id)
        if existing is not None:
            outcome = existing["outcome"]
            if outcome["execution_id"] != str(execution_id) or outcome["decision_id"] != str(decision_id):
                raise ResourceConflictError("Existing feedback identity mismatch.")
            return {"created": False, "source": "database", "cache_stored": False, "data": existing}
        tracking = await recovery_outcome_tracking_service.track(session, request=request)
        outcome_record, outcome_created = await outcomes.save(tracking=tracking)
        stored_tracking = serialize_outcome(outcome_record, payment_id=payment_id)
        reward = recovery_reward_service.calculate(outcome=stored_tracking.outcome)
        feedback_record, feedback_created = await feedbacks.save(outcome=stored_tracking.outcome, reward=reward)
        stored_reward = serialize_feedback(feedback_record, outcome=stored_tracking.outcome)
        if outcome_created != feedback_created:
            raise ResourceConflictError("Outcome and feedback creation mismatch.")
        # The caller owns commit and rollback. Never cache here.
        return {"created": outcome_created, "source": "database", "cache_stored": False,
                "data": self.build_payload(tracking=stored_tracking, reward=stored_reward)}

    async def cache_committed_feedback(self, *, payment_id: str, feedback: dict) -> bool:
        validate_payment_id(payment_id)
        validate_feedback_payload(payment_id=payment_id, payload=feedback)
        # Independent session verifies that the records are committed.
        async with AsyncSessionLocal() as session:
            committed = await self._read_database_feedback(session, payment_id=payment_id)
        if committed is None or committed != feedback:
            return False
        try:
            return bool(await recovery_feedback_cache.set_feedback(payment_id=payment_id, feedback=committed))
        except Exception:
            logger.warning("Recovery feedback cache write failed.", exc_info=True)
            return False

    async def persist_feedback(self, *, payment_id: str, decision_id: UUID, execution_id: UUID) -> dict:
        validate_payment_id(payment_id)
        async with AsyncSessionLocal() as session:
            async with session.begin():
                result = await self.persist_in_transaction(session, payment_id=payment_id, decision_id=decision_id, execution_id=execution_id)
        # Cache only after successful commit.
        result["cache_stored"] = await self.cache_committed_feedback(payment_id=payment_id, feedback=result["data"])
        return result

    async def get_feedback(self, *, payment_id: str) -> dict:
        validate_payment_id(payment_id)
        cached = None
        try:
            cached = await recovery_feedback_cache.get_feedback(payment_id=payment_id)
            if cached is not None:
                validate_feedback_payload(payment_id=payment_id, payload=cached)
        except Exception:
            logger.warning("Recovery feedback cache read failed.", exc_info=True)
            cached = None
        # PostgreSQL remains authoritative even on a cache hit.
        async with AsyncSessionLocal() as session:
            committed = await self._read_database_feedback(session, payment_id=payment_id)
        if committed is None:
            raise ResourceNotFoundError("Recovery feedback was not found.")
        if cached is not None and cached == committed:
            return {"created": False, "source": "redis", "cache_stored": True, "data": cached}
        cache_stored = await self.cache_committed_feedback(payment_id=payment_id, feedback=committed)
        return {"created": False, "source": "database", "cache_stored": cache_stored, "data": committed}


recovery_feedback_storage_service = RecoveryFeedbackStorageService()
