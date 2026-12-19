"""Manage validated analytics cache entries."""

import hashlib
import json

from datetime import datetime, timezone

from pydantic import BaseModel, ValidationError

from app.cache.cache_keys import CacheKeys
from app.cache.cache_service import cache_service

from app.core.analytics_policy import analytics_policy

from app.schemas.analytics import AnalyticsRequest


ANALYTICS_CACHE_VERSION = "1.0.0"

SUPPORTED_OPERATIONS = frozenset({
    "payments",
    "predictions",
    "recovery",
    "outcomes",
    "time_series",
    "report",
})


class AnalyticsCache:

    def __init__(self, backend=None):

        self.backend = (
            cache_service
            if backend is None
            else backend
        )

        self.ttl = analytics_policy.cache_ttl

        self.enabled = analytics_policy.cache_enabled

    @staticmethod
    def normalize_request(
        request: AnalyticsRequest,
    ) -> AnalyticsRequest:

        return AnalyticsRequest.model_validate_json(
            request.model_dump_json()
        )

    def build_key(
        self,
        operation: str,
        request: AnalyticsRequest,
    ) -> str:

        if operation not in SUPPORTED_OPERATIONS:

            raise ValueError(
                "Unsupported analytics cache operation."
            )

        request = self.normalize_request(request)

        identity = {
            "version": ANALYTICS_CACHE_VERSION,
            "operation": operation,
            "request": request.model_dump(mode="json"),
        }

        serialized = json.dumps(
            identity,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )

        digest = hashlib.sha256(
            serialized.encode("utf-8")
        ).hexdigest()

        return CacheKeys._build(
            "analytics",
            f"{operation}_{digest}",
        )

    @staticmethod
    def validate_response(
        response: BaseModel,
        request: AnalyticsRequest,
        operation: str,
    ) -> None:

        metadata = response.metadata

        if metadata.source != "DATABASE":

            raise ValueError(
                "Only database-derived analytics may be cached."
            )

        if metadata.date_range != request.date_range:

            raise ValueError(
                "Cached date range mismatch."
            )

        if metadata.currency != request.currency:

            raise ValueError(
                "Cached currency mismatch."
            )

        if metadata.read_only is not True:

            raise ValueError(
                "Analytics must remain read-only."
            )

        if metadata.simulation_only is not True:

            raise ValueError(
                "Simulation policy mismatch."
            )

        if metadata.execution_authorized is not False:

            raise ValueError(
                "Execution authorization is prohibited."
            )

        if metadata.live_learning_enabled is not False:

            raise ValueError(
                "Live learning is prohibited."
            )

        if metadata.deployment_status != "NOT_APPROVED":

            raise ValueError(
                "Deployment policy mismatch."
            )

        if operation == "time_series":

            if response.interval != request.interval:

                raise ValueError(
                    "Cached interval mismatch."
                )

        if operation == "report":

            if response.report_type != request.report_type:

                raise ValueError(
                    "Cached report type mismatch."
                )

            if response.report_format != request.report_format:

                raise ValueError(
                    "Cached report format mismatch."
                )

    async def get(
        self,
        *,
        operation: str,
        request: AnalyticsRequest,
        response_model: type[BaseModel],
    ) -> BaseModel | None:

        if not self.enabled:

            return None

        key = self.build_key(
            operation,
            request,
        )

        envelope = await self.backend.get(key)

        if envelope is None:

            return None

        try:

            if not isinstance(envelope, dict):

                raise ValueError(
                    "Invalid cache envelope."
                )

            if envelope.get("version") != ANALYTICS_CACHE_VERSION:

                raise ValueError(
                    "Cache version mismatch."
                )

            if envelope.get("key") != key:

                raise ValueError(
                    "Cache identity mismatch."
                )

            if envelope.get("operation") != operation:

                raise ValueError(
                    "Cache operation mismatch."
                )

            if envelope.get("response_model") != (
                response_model.__name__
            ):

                raise ValueError(
                    "Cache response model mismatch."
                )

            response = response_model.model_validate_json(
                json.dumps(
                    envelope["data"],
                    allow_nan=False,
                )
            )

            self.validate_response(
                response,
                request,
                operation,
            )

            age = (
                datetime.now(timezone.utc)
                - response.metadata.generated_at
            ).total_seconds()

            if not 0 <= age < self.ttl:

                raise ValueError(
                    "Cached analytics has expired."
                )

            return response

        except (
            ValidationError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            OverflowError,
        ):

            await self.backend.delete(key)

            return None

    async def set(
        self,
        *,
        operation: str,
        request: AnalyticsRequest,
        response: BaseModel,
    ) -> bool:

        if not self.enabled:

            return False

        response = type(response).model_validate_json(
            response.model_dump_json()
        )

        self.validate_response(
            response,
            request,
            operation,
        )

        age = (
            datetime.now(timezone.utc)
            - response.metadata.generated_at
        ).total_seconds()

        if not 0 <= age < self.ttl:

            return False

        key = self.build_key(
            operation,
            request,
        )

        envelope = {
            "version": ANALYTICS_CACHE_VERSION,
            "key": key,
            "operation": operation,
            "response_model": type(response).__name__,
            "data": response.model_dump(mode="json"),
        }

        remaining_ttl = max(
            1,
            int(self.ttl - age),
        )

        return await self.backend.set(
            key,
            envelope,
            ttl=remaining_ttl,
        )

    async def invalidate(
        self,
        *,
        operation: str,
        request: AnalyticsRequest,
    ) -> bool:

        key = self.build_key(
            operation,
            request,
        )

        return await self.backend.delete(key)

    async def get_ttl(
        self,
        *,
        operation: str,
        request: AnalyticsRequest,
    ) -> int | None:

        key = self.build_key(
            operation,
            request,
        )

        return await self.backend.get_ttl(key)


analytics_cache = AnalyticsCache()