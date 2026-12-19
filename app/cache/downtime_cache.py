"""Manage cached payment gateway downtime records."""

from typing import Any

from app.cache.cache_keys import CacheKeys
from app.cache.cache_policy import CacheTTL
from app.cache.cache_service import cache_service


class DowntimeCache:
    """Provide Redis operations for downtime state."""

    async def get(
        self,
        downtime_id: str,
    ) -> dict[str, Any] | None:

        key = CacheKeys.downtime(downtime_id)

        data = await cache_service.get(key)

        if not isinstance(data, dict):
            return None

        if data.get("razorpay_downtime_id") != downtime_id:
            return None

        return data

    async def set(
        self,
        downtime_id: str,
        data: dict[str, Any],
    ) -> bool:

        key = CacheKeys.downtime(downtime_id)

        return await cache_service.set(
            key,
            data,
            ttl=int(CacheTTL.DOWNTIME),
        )

    async def invalidate(
        self,
        downtime_id: str,
    ) -> bool:

        key = CacheKeys.downtime(downtime_id)

        return await cache_service.delete(key)


downtime_cache = DowntimeCache()