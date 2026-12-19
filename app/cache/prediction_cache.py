"""Cache persisted payment diagnosis records."""

import re

from typing import Any

from app.cache.cache_keys import CacheKeys
from app.cache.cache_policy import CacheTTL
from app.cache.cache_service import cache_service


PREDICTION_CACHE_VERSION = "1.0.0"

PREDICTION_CACHE_TTL = int(CacheTTL.PREDICTION)


class PredictionCache:

    @staticmethod
    def validate_payment_id(payment_id: str) -> None:

        if (
            not isinstance(payment_id, str)
            or not re.fullmatch(
                r"pay_[A-Za-z0-9_-]{1,96}",
                payment_id,
            )
        ):
            raise ValueError("Invalid payment identifier")

    async def set_prediction(
        self,
        *,
        payment_id: str,
        prediction: dict[str, Any],
    ) -> bool:

        self.validate_payment_id(payment_id)

        if prediction.get("payment_id") != payment_id:
            raise ValueError("Payment identifier mismatch")

        if not prediction.get("id"):
            raise ValueError("Persisted prediction ID is required")

        if prediction.get("recovery_blocked") is not True:
            raise ValueError("Recovery must remain blocked")

        if prediction.get(
            "automatic_payment_retry_allowed"
        ) is not False:
            raise ValueError("Automatic retry is not allowed")

        if prediction.get("manual_review_required") is not True:
            raise ValueError("Manual review must remain required")

        payload = {
            "schema_version": PREDICTION_CACHE_VERSION,
            "payment_id": payment_id,
            "prediction": prediction,
        }

        return await cache_service.set(
            CacheKeys.prediction(payment_id),
            payload,
            ttl=PREDICTION_CACHE_TTL,
        )

    async def get_prediction(
        self,
        *,
        payment_id: str,
    ) -> dict[str, Any] | None:

        self.validate_payment_id(payment_id)

        payload = await cache_service.get(
            CacheKeys.prediction(payment_id)
        )

        if not isinstance(payload, dict):
            return None

        if payload.get(
            "schema_version"
        ) != PREDICTION_CACHE_VERSION:
            return None

        if payload.get("payment_id") != payment_id:
            return None

        prediction = payload.get("prediction")

        if not isinstance(prediction, dict):
            return None

        if prediction.get("payment_id") != payment_id:
            return None

        if not prediction.get("id"):
            return None

        if prediction.get("recovery_blocked") is not True:
            return None

        if prediction.get(
            "automatic_payment_retry_allowed"
        ) is not False:
            return None

        if prediction.get("manual_review_required") is not True:
            return None

        return prediction

    async def invalidate_prediction(
        self,
        *,
        payment_id: str,
    ) -> bool:

        self.validate_payment_id(payment_id)

        return await cache_service.delete(
            CacheKeys.prediction(payment_id)
        )

    async def get_ttl(
        self,
        *,
        payment_id: str,
    ) -> int | None:

        self.validate_payment_id(payment_id)

        return await cache_service.get_ttl(
            CacheKeys.prediction(payment_id)
        )


prediction_cache = PredictionCache()