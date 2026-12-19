"""Manage asynchronous Redis connections for backend services."""

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import get_api_settings
from app.core.exceptions import ServiceUnavailableError


_redis_client: Redis | None = None


def get_redis_client() -> Redis:
    """Return the shared Redis client."""

    global _redis_client

    settings = get_api_settings()

    if not settings.redis_enabled:
        raise ServiceUnavailableError(
            "Redis integration is disabled."
        )

    if _redis_client is None:
        _redis_client = Redis.from_url(
            settings.redis_url.get_secret_value(),
            max_connections=settings.redis_max_connections,
            socket_timeout=settings.redis_socket_timeout,
            socket_connect_timeout=settings.redis_connect_timeout,
            health_check_interval=(
                settings.redis_health_check_interval
            ),
            decode_responses=True,
        )

    return _redis_client


async def check_redis_connection() -> bool:
    """Check whether Redis is available."""

    try:
        client = get_redis_client()
        return bool(await client.ping())

    except (RedisError, ServiceUnavailableError):
        return False


async def close_redis_connection() -> None:
    """Close the Redis client and its connection pool."""

    global _redis_client

    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None