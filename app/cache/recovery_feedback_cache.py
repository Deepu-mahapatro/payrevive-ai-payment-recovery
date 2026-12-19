"""Cache committed recovery outcome and feedback records."""

import json

from app.cache.cache_keys import CacheKeys
from app.cache.cache_policy import CacheTTL
from app.cache.cache_service import cache_service

from app.core.feedback_policy import (
    FEEDBACK_SCHEMA_VERSION,
    FEEDBACK_CACHE_TTL_SECONDS,
)

from app.repositories.recovery_execution_repository import (
    validate_payment_id,
)

from app.repositories.recovery_outcome_repository import (
    validate_tracking_payload,
)

from app.repositories.recovery_feedback_repository import (
    validate_reward_identity,
)

from app.schemas.recovery_outcome_tracking import (
    RecoveryOutcomeTrackingResult,
)

from app.schemas.recovery_reward import RecoveryRewardResult


RECOVERY_FEEDBACK_CACHE_VERSION = FEEDBACK_SCHEMA_VERSION

RECOVERY_FEEDBACK_CACHE_TTL = int(
    CacheTTL.RECOVERY_FEEDBACK
)


def validate_feedback_payload(
    *,
    payment_id: str,
    payload: dict,
) -> None:

    validate_payment_id(payment_id)

    if not isinstance(payload, dict):
        raise ValueError("Invalid feedback payload.")

    if set(payload) != {
        "outcome",
        "observation",
        "feedback",
    }:
        raise ValueError("Invalid feedback payload fields.")

    tracking = RecoveryOutcomeTrackingResult.model_validate_json(
        json.dumps(
            {
                "outcome": payload["outcome"],
                "observation": payload["observation"],
            },
            allow_nan=False,
        )
    )

    tracking = validate_tracking_payload(tracking)

    reward = RecoveryRewardResult.model_validate_json(
        json.dumps(
            payload["feedback"],
            allow_nan=False,
        )
    )

    if tracking.outcome.payment_id != payment_id:
        raise ValueError("Cached payment identity mismatch.")

    validate_reward_identity(
        outcome=tracking.outcome,
        reward=reward,
    )


class RecoveryFeedbackCache:

    async def set_feedback(
        self,
        *,
        payment_id: str,
        feedback: dict,
    ) -> bool:

        validate_feedback_payload(
            payment_id=payment_id,
            payload=feedback,
        )

        if (
            RECOVERY_FEEDBACK_CACHE_TTL
            != FEEDBACK_CACHE_TTL_SECONDS
        ):
            raise RuntimeError("Feedback TTL policy mismatch.")

        envelope = {
            "schema_version": RECOVERY_FEEDBACK_CACHE_VERSION,
            "payment_id": payment_id,
            "data": feedback,
        }

        return await cache_service.set(
            CacheKeys.recovery_feedback(payment_id),
            envelope,
            ttl=RECOVERY_FEEDBACK_CACHE_TTL,
        )

    async def get_feedback(
        self,
        *,
        payment_id: str,
    ) -> dict | None:

        validate_payment_id(payment_id)

        envelope = await cache_service.get(
            CacheKeys.recovery_feedback(payment_id)
        )

        if not isinstance(envelope, dict):
            return None

        if envelope.get("schema_version") != (
            RECOVERY_FEEDBACK_CACHE_VERSION
        ):
            return None

        if envelope.get("payment_id") != payment_id:
            return None

        payload = envelope.get("data")

        try:

            validate_feedback_payload(
                payment_id=payment_id,
                payload=payload,
            )

        except (
            ValueError,
            TypeError,
            KeyError,
            OverflowError,
            AttributeError,
        ):

            return None

        return payload

    async def invalidate_feedback(
        self,
        *,
        payment_id: str,
    ) -> bool:

        validate_payment_id(payment_id)

        return await cache_service.delete(
            CacheKeys.recovery_feedback(payment_id)
        )

    async def get_ttl(
        self,
        *,
        payment_id: str,
    ) -> int | None:

        validate_payment_id(payment_id)

        return await cache_service.get_ttl(
            CacheKeys.recovery_feedback(payment_id)
        )


recovery_feedback_cache = RecoveryFeedbackCache()