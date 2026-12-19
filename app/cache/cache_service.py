"""Provide reusable Redis cache operations for backend services."""

import json
import logging
from typing import Any

from redis.exceptions import RedisError

from app.cache.redis_client import get_redis_client
from app.core.config import get_api_settings
from app.core.exceptions import ServiceUnavailableError


logger = logging.getLogger(__name__)


class CacheService:
    """Manage cached data using asynchronous Redis operations."""

    async def set(
        self,
        key: str,
        value: Any,
        ttl: int | None = None,
    ) -> bool:
        """Store JSON-compatible data with an expiration time."""

        if ttl is None:
            ttl = get_api_settings().redis_default_ttl

        if type(ttl) is not int or ttl <= 0:
            raise ValueError("TTL must be a positive integer.")

        serialized_value = json.dumps(
            value,
            allow_nan=False,
        )

        try:
            client = get_redis_client()

            return bool(
                await client.set(
                    key,
                    serialized_value,
                    ex=ttl,
                )
            )

        except (RedisError, ServiceUnavailableError):
            logger.warning("Cache write unavailable.")
            return False

    async def get(self, key: str) -> Any | None:
        """Retrieve and deserialize cached data."""

        try:
            client = get_redis_client()
            value = await client.get(key)

            if value is None:
                return None

            return json.loads(value)

        except (
            RedisError,
            ServiceUnavailableError,
            json.JSONDecodeError,
        ):
            logger.warning("Cache read unavailable.")
            return None

    async def delete(self, key: str) -> bool:
        """Delete a cached key."""

        try:
            client = get_redis_client()
            return bool(await client.delete(key))

        except (RedisError, ServiceUnavailableError):
            logger.warning("Cache deletion unavailable.")
            return False

    async def exists(self, key: str) -> bool:
        """Check whether a cached key exists."""

        try:
            client = get_redis_client()
            return bool(await client.exists(key))

        except (RedisError, ServiceUnavailableError):
            logger.warning("Cache existence check unavailable.")
            return False

    async def expire(self, key: str, ttl: int) -> bool:
        """Update the expiration time of an existing key."""

        if type(ttl) is not int or ttl <= 0:
            raise ValueError("TTL must be a positive integer.")

        try:
            client = get_redis_client()
            return bool(await client.expire(key, ttl))

        except (RedisError, ServiceUnavailableError):
            logger.warning("Cache expiration update unavailable.")
            return False

    async def get_ttl(self, key: str) -> int | None:
        """Return the remaining expiration time in seconds."""

        try:
            client = get_redis_client()
            return await client.ttl(key)

        except (RedisError, ServiceUnavailableError):
            logger.warning("Cache TTL check unavailable.")
            return None


# Shared cache service instance
cache_service = CacheService()