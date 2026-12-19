"""Cache persisted payment recovery decisions."""

from typing import Any

from app.cache.cache_keys import CacheKeys
from app.cache.cache_policy import CacheTTL
from app.cache.cache_service import cache_service

from app.repositories.recovery_decision_repository import (
    validate_decision_payload,
    validate_payment_id,
    validate_timestamp,
    validate_uuid,
)


RECOVERY_DECISION_CACHE_VERSION = "1.0.0"

RECOVERY_DECISION_CACHE_TTL = int(
    CacheTTL.RECOVERY_DECISION
)


def validate_cached_decision(
    payment_id: str,
    decision: dict[str, Any],
) -> None:

    validate_payment_id(payment_id)

    if not isinstance(decision, dict):

        raise ValueError(
            "Invalid cached decision."
        )

    if decision.get("payment_id") != payment_id:

        raise ValueError(
            "Cached payment identifier mismatch."
        )

    validate_uuid(
        decision.get("internal_payment_id")
    )

    validate_timestamp(
        decision.get("updated_at")
    )

    response = {
        key: value
        for key, value in decision.items()
        if key not in {
            "internal_payment_id",
            "updated_at",
        }
    }

    validate_decision_payload(response)


class RecoveryDecisionCache:

    async def set_decision(
        self,
        *,
        payment_id: str,
        decision: dict[str, Any],
    ) -> bool:

        validate_cached_decision(
            payment_id,
            decision,
        )

        envelope = {
            "schema_version": (
                RECOVERY_DECISION_CACHE_VERSION
            ),
            "payment_id": payment_id,
            "decision": decision,
        }

        return await cache_service.set(
            CacheKeys.recovery_decision(
                payment_id
            ),
            envelope,
            ttl=RECOVERY_DECISION_CACHE_TTL,
        )

    async def get_decision(
        self,
        *,
        payment_id: str,
    ) -> dict[str, Any] | None:

        validate_payment_id(payment_id)

        envelope = await cache_service.get(
            CacheKeys.recovery_decision(
                payment_id
            )
        )

        if not isinstance(envelope, dict):

            return None

        if envelope.get("schema_version") != (
            RECOVERY_DECISION_CACHE_VERSION
        ):

            return None

        if envelope.get("payment_id") != payment_id:

            return None

        decision = envelope.get("decision")

        try:

            validate_cached_decision(
                payment_id,
                decision,
            )

        except (
            ValueError,
            TypeError,
            KeyError,
            OverflowError,
        ):

            return None

        return decision

    async def invalidate_decision(
        self,
        *,
        payment_id: str,
    ) -> bool:

        validate_payment_id(payment_id)

        return await cache_service.delete(
            CacheKeys.recovery_decision(
                payment_id
            )
        )

    async def get_ttl(
        self,
        *,
        payment_id: str,
    ) -> int | None:

        validate_payment_id(payment_id)

        return await cache_service.get_ttl(
            CacheKeys.recovery_decision(
                payment_id
            )
        )


recovery_decision_cache = RecoveryDecisionCache()