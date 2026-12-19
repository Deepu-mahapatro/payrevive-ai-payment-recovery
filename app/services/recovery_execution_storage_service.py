"""Coordinate transactional recovery execution storage."""

import logging

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import AsyncSessionLocal

from app.core.exceptions import ResourceNotFoundError

from app.schemas.recovery_execution_result import (
    RecoveryExecutionRequest,
)

from app.repositories.recovery_execution_repository import (
    RecoveryExecutionRepository,
    validate_payment_id,
)

from app.cache.recovery_execution_cache import (
    recovery_execution_cache,
)

from app.services.recovery_execution_service import (
    recovery_execution_service,
)


logger = logging.getLogger(__name__)


class RecoveryExecutionStorageService:

    async def persist_in_transaction(
        self,
        session: AsyncSession,
        *,
        payment_id: str,
        decision_id: UUID,
    ) -> dict:

        validate_payment_id(payment_id)

        if not isinstance(decision_id, UUID):
            raise ValueError("Invalid recovery decision ID.")

        if not session.in_transaction():
            raise RuntimeError(
                "An active database transaction is required."
            )

        repository = RecoveryExecutionRepository(session)

        await repository.lock_context(
            payment_id=payment_id,
            decision_id=decision_id,
        )

        existing = await repository.get_payload(
            payment_id=payment_id
        )

        if existing is not None:

            if existing["decision_id"] != str(decision_id):
                raise ValueError("Existing decision mismatch.")

            return {
                "created": False,
                "source": "database",
                "execution": existing,
            }

        result = await recovery_execution_service.execute_payment(
            session,
            request=RecoveryExecutionRequest(
                payment_id=payment_id,
                decision_id=decision_id,
            ),
        )

        execution = await repository.save(
            payment_id=payment_id,
            payload=result.model_dump(mode="json"),
        )

        payload = await repository.get_payload(
            payment_id=payment_id
        )

        if payload is None:
            raise RuntimeError(
                "Persisted execution could not be retrieved."
            )

        return {
            "created": execution.id == result.execution_id,
            "source": "database",
            "execution": payload,
        }

    async def cache_committed_execution(
        self,
        *,
        payment_id: str,
        execution: dict,
    ) -> bool:

        try:

            return await recovery_execution_cache.set_execution(
                payment_id=payment_id,
                execution=execution,
            )

        except Exception:

            logger.warning(
                "Recovery execution cache write failed."
            )

            return False

    async def persist_execution(
        self,
        *,
        payment_id: str,
        decision_id: UUID,
    ) -> dict:

        async with AsyncSessionLocal() as session:

            async with session.begin():

                result = await self.persist_in_transaction(
                    session,
                    payment_id=payment_id,
                    decision_id=decision_id,
                )

        result["cache_stored"] = (
            await self.cache_committed_execution(
                payment_id=payment_id,
                execution=result["execution"],
            )
        )

        return result

    async def get_execution(
        self,
        *,
        payment_id: str,
    ) -> dict:

        validate_payment_id(payment_id)

        async with AsyncSessionLocal() as session:

            repository = RecoveryExecutionRepository(session)

            stored = await repository.get_payload(
                payment_id=payment_id
            )

        if stored is None:

            await self.invalidate_cache(
                payment_id=payment_id
            )

            raise ResourceNotFoundError(
                "Recovery execution not found."
            )

        try:

            cached = await recovery_execution_cache.get_execution(
                payment_id=payment_id
            )

            if cached == stored:

                return {
                    "source": "redis",
                    "execution": cached,
                }

        except Exception:

            logger.warning(
                "Recovery execution cache read failed."
            )

        await self.cache_committed_execution(
            payment_id=payment_id,
            execution=stored,
        )

        return {
            "source": "database",
            "execution": stored,
        }

    async def list_executions(
        self,
        *,
        offset: int = 0,
        limit: int = 20,
        execution_status: str | None = None,
    ) -> dict:

        async with AsyncSessionLocal() as session:

            repository = RecoveryExecutionRepository(session)

            items = await repository.list_executions(
                offset=offset,
                limit=limit,
                execution_status=execution_status,
            )

            total = await repository.count_executions(
                execution_status=execution_status
            )

        return {
            "source": "database",
            "items": items,
            "pagination": {
                "total": total,
                "offset": offset,
                "limit": limit,
                "returned": len(items),
                "has_more": offset + len(items) < total,
            },
        }

    async def invalidate_cache(
        self,
        *,
        payment_id: str,
    ) -> bool:

        try:

            return await recovery_execution_cache.invalidate_execution(
                payment_id=payment_id
            )

        except Exception:

            logger.warning(
                "Recovery execution cache invalidation failed."
            )

            return False


recovery_execution_storage_service = (
    RecoveryExecutionStorageService()
)