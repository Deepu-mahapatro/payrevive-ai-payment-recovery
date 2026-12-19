"""Prepare V2 database features and cache snapshots."""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.cache.feature_store_v2 import (
    feature_store_v2,
)

from app.features.database_features_v2 import (
    extract_database_features_v2,
)

from app.features.feature_contract_v2 import (
    RAW_FEATURES_V2,
)


logger = logging.getLogger(__name__)


class FeatureServiceV2:

    async def prepare_features(
        self,
        session: AsyncSession,
        *,
        payment_id: str,
    ) -> dict:

        features = await extract_database_features_v2(
            session,
            payment_id=payment_id,
        )

        missing = [
            name for name in RAW_FEATURES_V2
            if features[name] is None
        ]

        cache_stored = False

        try:

            cache_stored = (
                await feature_store_v2.set_features(
                    payment_id=payment_id,
                    features=features,
                )
            )

        except Exception as exc:

            logger.warning(
                "V2 cache unavailable: "
                "payment_id=%s error=%s",
                payment_id,
                type(exc).__name__,
            )

        logger.info(
            "V2 feature extraction completed: "
            "payment_id=%s total=%s "
            "available=%s missing=%s "
            "cache_stored=%s",
            payment_id,
            len(features),
            len(features) - len(missing),
            len(missing),
            cache_stored,
        )

        return {
            "payment_id": payment_id,
            "feature_version": "2.0.0",
            "feature_source": "database_extraction",
            "historical_mode": "cold_start",
            "features": features,
            "feature_count": len(features),
            "available_feature_count": (
                len(features) - len(missing)
            ),
            "missing_feature_count": len(missing),
            "missing_features": missing,
            "unavailable_reasons": {
                name: "HISTORICAL_EVIDENCE_UNAVAILABLE"
                for name in missing
            },
            "cache_stored": cache_stored,
            "recovery_blocked": True,
            "automatic_payment_retry_allowed": False,
            "manual_review_required": True,
            "recovery_block_reasons": [
                "REAL_WORLD_VALIDATION_REQUIRED",
                "AUTOMATIC_RECOVERY_NOT_APPROVED",
            ],
        }


feature_service_v2 = FeatureServiceV2()
