"""Version-isolated Redis snapshots for V2 features."""

import json
from datetime import datetime, timezone

from app.cache.cache_keys import CacheKeys
from app.cache.cache_policy import CacheTTL
from app.cache.cache_service import cache_service

from app.features.feature_contract_v2 import (
    RAW_FEATURES_V2,
)


FEATURE_STORE_VERSION = "2.0.0"
FEATURE_STORE_TTL = int(CacheTTL.FEATURES)


class FeatureStoreV2:

    @staticmethod
    def key(payment_id: str) -> str:

        return CacheKeys.features(
            payment_id
        ) + ":v2"

    @staticmethod
    def validate_features(features: dict) -> None:

        if not isinstance(features, dict):
            raise ValueError("Invalid feature mapping")

        if set(features) != set(RAW_FEATURES_V2):
            raise ValueError(
                "Invalid V2 feature coverage"
            )

        json.dumps(features, allow_nan=False)

    async def set_features(
        self,
        *,
        payment_id: str,
        features: dict,
    ) -> bool:

        self.validate_features(features)

        missing = [
            name for name in RAW_FEATURES_V2
            if features[name] is None
        ]

        payload = {
            "schema_version": FEATURE_STORE_VERSION,
            "payment_id": payment_id,
            "cached_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "features": features,
            "feature_count": len(RAW_FEATURES_V2),
            "available_feature_count": (
                len(RAW_FEATURES_V2) - len(missing)
            ),
            "missing_feature_count": len(missing),
            "missing_features": missing,
            "historical_mode": "cold_start",
        }

        return await cache_service.set(
            self.key(payment_id),
            payload,
            ttl=FEATURE_STORE_TTL,
        )

    async def get_features(
        self,
        *,
        payment_id: str,
    ) -> dict | None:

        payload = await cache_service.get(
            self.key(payment_id)
        )

        if not isinstance(payload, dict):
            return None

        if payload.get("schema_version") != (
            FEATURE_STORE_VERSION
        ):
            return None

        if payload.get("payment_id") != payment_id:
            return None

        try:
            self.validate_features(
                payload.get("features")
            )
        except (ValueError, TypeError):
            return None

        return payload

    async def invalidate_features(
        self,
        *,
        payment_id: str,
    ) -> bool:

        return await cache_service.delete(
            self.key(payment_id)
        )

    async def get_ttl(
        self,
        *,
        payment_id: str,
    ):

        return await cache_service.get_ttl(
            self.key(payment_id)
        )


feature_store_v2 = FeatureStoreV2()
