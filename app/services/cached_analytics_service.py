"""Provide cache-aside access to analytics services."""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from app.cache.analytics_cache import analytics_cache

from app.schemas.analytics import AnalyticsRequest

from app.schemas.payment_analytics import (
    PaymentAnalyticsResponse,
)

from app.schemas.analytics_report import (
    PaymentTimeSeriesResponse,
    AnalyticsReportResult,
)

from app.schemas.outcome_analytics import (
    OutcomeAnalyticsResponse,
)

from app.services.payment_analytics_service import (
    payment_analytics_service,
)

from app.services.prediction_analytics_service import (
    prediction_analytics_service,
)

from app.services.recovery_analytics_service import (
    recovery_analytics_service,
)

from app.services.outcome_analytics_service import (
    outcome_analytics_service,
)

from app.services.analytics_time_series_service import (
    analytics_time_series_service,
)

from app.services.analytics_report_service import (
    analytics_report_service,
)


@dataclass(frozen=True, slots=True)
class CachedAnalyticsResult:

    data: BaseModel

    served_from: Literal["DATABASE", "REDIS"]


class CachedAnalyticsService:

    def __init__(self, cache=None):

        self.cache = (
            analytics_cache
            if cache is None
            else cache
        )

    async def fetch(
        self,
        *,
        operation: str,
        request: AnalyticsRequest,
        response_model: type[BaseModel],
        loader,
        use_cache: bool = True,
    ) -> CachedAnalyticsResult:

        request = self.cache.normalize_request(
            request
        )

        if use_cache:

            cached = await self.cache.get(
                operation=operation,
                request=request,
                response_model=response_model,
            )

            if cached is not None:

                return CachedAnalyticsResult(
                    data=cached,
                    served_from="REDIS",
                )

        response = await loader(
            request=request
        )

        response = response_model.model_validate_json(
            response.model_dump_json()
        )

        self.cache.validate_response(
            response,
            request,
            operation,
        )

        if use_cache:

            await self.cache.set(
                operation=operation,
                request=request,
                response=response,
            )

        return CachedAnalyticsResult(
            data=response,
            served_from="DATABASE",
        )

    async def get_payments(
        self,
        *,
        request: AnalyticsRequest,
        use_cache: bool = True,
    ):

        return await self.fetch(
            operation="payments",
            request=request,
            response_model=PaymentAnalyticsResponse,
            loader=payment_analytics_service.get_analytics,
            use_cache=use_cache,
        )

    async def get_outcomes(
        self,
        *,
        request: AnalyticsRequest,
        use_cache: bool = True,
    ):

        return await self.fetch(
            operation="outcomes",
            request=request,
            response_model=OutcomeAnalyticsResponse,
            loader=outcome_analytics_service.get_analytics,
            use_cache=use_cache,
        )

    async def get_time_series(
        self,
        *,
        request: AnalyticsRequest,
        use_cache: bool = True,
    ):

        return await self.fetch(
            operation="time_series",
            request=request,
            response_model=PaymentTimeSeriesResponse,
            loader=analytics_time_series_service.get_analytics,
            use_cache=use_cache,
        )

    async def get_report(
        self,
        *,
        request: AnalyticsRequest,
        use_cache: bool = True,
    ):

        return await self.fetch(
            operation="report",
            request=request,
            response_model=AnalyticsReportResult,
            loader=analytics_report_service.generate_report,
            use_cache=use_cache,
        )

    async def get_predictions(
        self,
        *,
        request: AnalyticsRequest,
        use_cache: bool = True,
    ):

        report_request = AnalyticsRequest.model_validate_json(
            request.model_copy(
                update={
                    "report_type": "predictions",
                    "report_format": "json",
                }
            ).model_dump_json()
        )

        return await self.get_report(
            request=report_request,
            use_cache=use_cache,
        )

    async def get_recovery(
        self,
        *,
        request: AnalyticsRequest,
        use_cache: bool = True,
    ):

        report_request = AnalyticsRequest.model_validate_json(
            request.model_copy(
                update={
                    "report_type": "recovery_decisions",
                    "report_format": "json",
                }
            ).model_dump_json()
        )

        return await self.get_report(
            request=report_request,
            use_cache=use_cache,
        )

    async def invalidate(
        self,
        *,
        operation: str,
        request: AnalyticsRequest,
    ) -> bool:

        return await self.cache.invalidate(
            operation=operation,
            request=request,
        )


cached_analytics_service = CachedAnalyticsService()