"""Manage payment feature extraction and Redis snapshots."""

import logging

from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.cache.feature_store import (
    FeatureSnapshot,
    feature_store,
)

from app.features.feature_pipeline import (
    FeaturePipelineResult,
    run_feature_pipeline,
    build_feature_pipeline_result,
)

from app.features.payment_features import (
    PaymentFeatureContext,
)


logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class FeatureServiceResult:

    pipeline_result: FeaturePipelineResult

    cache_stored: bool

    def to_dict(self) -> dict[str, Any]:

        result = self.pipeline_result.to_dict()

        result["cache_stored"] = self.cache_stored

        result["feature_source"] = "database_extraction"

        return result


class FeatureService:

    async def store_pipeline_result(
        self,
        *,
        result: FeaturePipelineResult,
    ) -> FeatureServiceResult:

        cache_stored = await feature_store.set_features(

            snapshot=result.snapshot,
        )

        if cache_stored:

            logger.info(
                "Feature snapshot stored: payment_id=%s",
                result.snapshot.payment_id,
            )

        else:

            logger.warning(
                "Feature snapshot cache unavailable: payment_id=%s",
                result.snapshot.payment_id,
            )

        logger.info(
            (
                "Feature extraction completed: "
                "payment_id=%s available=%s missing=%s"
            ),
            result.snapshot.payment_id,
            result.snapshot.available_feature_count,
            result.snapshot.missing_feature_count,
        )

        return FeatureServiceResult(

            pipeline_result=result,

            cache_stored=cache_stored,
        )

    async def prepare_features(
        self,
        session: AsyncSession,
        *,
        payment_id: str,
    ) -> FeatureServiceResult:

        result = await run_feature_pipeline(

            session,

            payment_id=payment_id,
        )

        return await self.store_pipeline_result(

            result=result,
        )

    async def prepare_features_from_context(
        self,
        session: AsyncSession,
        *,
        context: PaymentFeatureContext,
    ) -> FeatureServiceResult:

        result = await build_feature_pipeline_result(

            session,

            context=context,
        )

        return await self.store_pipeline_result(

            result=result,
        )

    async def get_cached_features(
        self,
        *,
        payment_id: str,
    ) -> FeatureSnapshot | None:

        return await feature_store.get_features(

            payment_id=payment_id,
        )

    async def invalidate_cached_features(
        self,
        *,
        payment_id: str,
    ) -> bool:

        return await feature_store.invalidate_features(

            payment_id=payment_id,
        )


feature_service = FeatureService()