"""Cache committed recovery execution records."""

from app.cache.cache_keys import CacheKeys
from app.cache.cache_policy import CacheTTL
from app.cache.cache_service import cache_service

from app.repositories.recovery_execution_repository import (
    validate_stored_execution,
    validate_payment_id,
)


RECOVERY_EXECUTION_CACHE_VERSION = "1.0.0"

RECOVERY_EXECUTION_CACHE_TTL = int(
    CacheTTL.RECOVERY_EXECUTION
)


class RecoveryExecutionCache:

    async def set_execution(
        self,
        *,
        payment_id: str,
        execution: dict,
    ) -> bool:

        validate_payment_id(payment_id)

        validate_stored_execution(execution)

        if execution["payment_id"] != payment_id:
            raise ValueError("Cached payment mismatch.")

        envelope = {
            "schema_version": (
                RECOVERY_EXECUTION_CACHE_VERSION
            ),
            "payment_id": payment_id,
            "execution": execution,
        }

        return await cache_service.set(
            CacheKeys.recovery_execution(payment_id),
            envelope,
            ttl=RECOVERY_EXECUTION_CACHE_TTL,
        )

    async def get_execution(
        self,
        *,
        payment_id: str,
    ) -> dict | None:

        validate_payment_id(payment_id)

        envelope = await cache_service.get(
            CacheKeys.recovery_execution(payment_id)
        )

        if not isinstance(envelope, dict):
            return None

        if envelope.get("schema_version") != (
            RECOVERY_EXECUTION_CACHE_VERSION
        ):
            return None

        if envelope.get("payment_id") != payment_id:
            return None

        execution = envelope.get("execution")

        try:

            validate_stored_execution(execution)

            if execution["payment_id"] != payment_id:
                return None

        except (
            ValueError,
            TypeError,
            KeyError,
            OverflowError,
            AttributeError,
        ):

            return None

        return execution

    async def invalidate_execution(
        self,
        *,
        payment_id: str,
    ) -> bool:

        validate_payment_id(payment_id)

        return await cache_service.delete(
            CacheKeys.recovery_execution(payment_id)
        )

    async def get_ttl(
        self,
        *,
        payment_id: str,
    ) -> int | None:

        validate_payment_id(payment_id)

        return await cache_service.get_ttl(
            CacheKeys.recovery_execution(payment_id)
        )


recovery_execution_cache = RecoveryExecutionCache()