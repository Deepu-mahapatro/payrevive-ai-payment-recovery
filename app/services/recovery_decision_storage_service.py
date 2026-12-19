"""Coordinate recovery decision persistence and caching."""

import logging

from typing import Any
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Payment,
    Order,
    Prediction,
)
from app.core.exceptions import ResourceNotFoundError

from app.db.session import AsyncSessionLocal

from app.cache.recovery_decision_cache import (
    recovery_decision_cache,
)

from app.repositories.recovery_decision_repository import (
    RecoveryDecisionRepository,
    validate_payment_id,
)

from app.services.recovery_decision_service import (
    recovery_decision_service,
)


logger = logging.getLogger(__name__)


class RecoveryDecisionStorageService:

    async def cache_committed_decision(
        self,
        *,
        payment_id: str,
        decision: dict[str, Any],
    ) -> bool:

        try:

            return await recovery_decision_cache.set_decision(
                payment_id=payment_id,
                decision=decision,
            )

        except Exception:

            logger.warning(
                "Recovery decision cache write unavailable."
            )

            return False
    async def persist_in_transaction(
        self,
        session: AsyncSession,
        *,
        payment_id: str,
    ) -> dict[str, Any]:

        validate_payment_id(payment_id)

        if not session.in_transaction():

            raise RuntimeError(
                "Active database transaction required."
            )

        repository = RecoveryDecisionRepository(
            session
        )

        payment = await session.scalar(
            select(Payment)
            .where(
                Payment.razorpay_payment_id
                == payment_id
            )
            .with_for_update()
            .execution_options(
                populate_existing=True
            )
        )

        if payment is None:

            raise ResourceNotFoundError(
                "Payment record not found."
            )

        existing = await repository.get_payload(
            payment_id=payment_id
        )

        if existing is not None:

            return {
                "created": False,
                "source": "database",
                "decision": existing,
            }

        if payment.order_id is not None:

            await session.scalar(
                select(Order)
                .where(
                    Order.id == payment.order_id
                )
                .with_for_update()
                .execution_options(
                    populate_existing=True
                )
            )

        prediction = await session.scalar(
            select(Prediction)
            .where(
                Prediction.payment_id == payment.id
            )
            .with_for_update()
            .execution_options(
                populate_existing=True
            )
        )

        response = (
            await recovery_decision_service
            .decide_payment(
                session,
                payment_id=payment_id,
            )
        )

        response_payload = response.model_dump(
            mode="json"
        )

        if prediction is not None:

            response_payload.update(
                {
                    "predicted_cause": (
                        prediction.predicted_cause
                    ),
                    "diagnosis_confidence": (
                        prediction.confidence
                    ),
                    "model_version": (
                        prediction.model_version
                    ),
                }
            )

        decision = await repository.save(
            payment_id=payment_id,
            payload=response_payload,
        )

        created = (
            str(decision.id)
            == response_payload["decision_id"]
        )

        payload = await repository.get_payload(
            payment_id=payment_id
        )

        if payload is None:

            raise RuntimeError(
                "Persisted decision unavailable."
            )

        return {
            "created": created,
            "source": "database",
            "decision": payload,
        }
    async def persist_decision(
        self,
        *,
        payment_id: str,
    ) -> dict[str, Any]:

        validate_payment_id(payment_id)

        async with AsyncSessionLocal() as session:

            async with session.begin():

                result = (
                    await self.persist_in_transaction(
                        session,
                        payment_id=payment_id,
                    )
                )

        cache_stored = (
            await self.cache_committed_decision(
                payment_id=payment_id,
                decision=result["decision"],
            )
        )

        return {
            **result,
            "cache_stored": cache_stored,
        }
    async def get_decision(
        self,
        *,
        payment_id: str,
    ) -> dict[str, Any]:

        validate_payment_id(payment_id)

        # PostgreSQL remains the source of truth.

        async with AsyncSessionLocal() as session:

            repository = RecoveryDecisionRepository(
                session
            )

            database_payload = (
                await repository.get_payload(
                    payment_id=payment_id
                )
            )

        if database_payload is None:

            await self.invalidate_cache(
                payment_id=payment_id
            )

            raise ResourceNotFoundError(
                "Recovery decision record not found."
            )

        cached_payload = None

        try:

            cached_payload = (
                await recovery_decision_cache.get_decision(
                    payment_id=payment_id
                )
            )

        except Exception:

            logger.warning(
                "Recovery decision cache read unavailable."
            )

        if cached_payload == database_payload:

            return {
                "source": "redis",
                "decision": database_payload,
            }

        await self.cache_committed_decision(
            payment_id=payment_id,
            decision=database_payload,
        )

        return {
            "source": "database",
            "decision": database_payload,
        }

    async def list_decisions(
        self,
        *,
        offset: int = 0,
        limit: int = 20,
        decision_status: str | None = None,
        selected_action: str | None = None,
    ) -> dict[str, Any]:

        async with AsyncSessionLocal() as session:

            repository = RecoveryDecisionRepository(
                session
            )

            items = await repository.list_decisions(
                offset=offset,
                limit=limit,
                decision_status=decision_status,
                selected_action=selected_action,
            )

            total = await repository.count_decisions(
                decision_status=decision_status,
                selected_action=selected_action,
            )

        return {
            "source": "database",
            "pagination": {
                "total": total,
                "offset": offset,
                "limit": limit,
                "returned": len(items),
                "has_more": (
                    offset + len(items) < total
                ),
            },
            "items": items,
        }

    async def invalidate_cache(
        self,
        *,
        payment_id: str,
    ) -> bool:

        validate_payment_id(payment_id)

        try:

            return (
                await recovery_decision_cache
                .invalidate_decision(
                    payment_id=payment_id
                )
            )

        except Exception:

            logger.warning(
                "Recovery decision cache "
                "invalidation unavailable."
            )

            return False


recovery_decision_storage_service = (
    RecoveryDecisionStorageService()
)