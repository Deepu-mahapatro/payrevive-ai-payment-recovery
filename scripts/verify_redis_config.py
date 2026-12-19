"""Verify Redis configuration and connection from the backend."""

import asyncio
from urllib.parse import urlsplit

import redis.asyncio as redis

from app.core.config import get_api_settings


async def main():
    settings = get_api_settings()

    results = []

    def check(name, condition):
        results.append(bool(condition))
        status = "PASSED" if condition else "FAILED"
        print(f"[{status}] {name}")

    print("=" * 55)
    print("REDIS CONFIGURATION VERIFICATION")
    print("=" * 55)

    parsed = urlsplit(
        settings.redis_url.get_secret_value()
    )

    check("Redis enabled", settings.redis_enabled)

    check(
        "Redis URL scheme",
        parsed.scheme in {"redis", "rediss"},
    )

    check("Redis hostname configured", bool(parsed.hostname))

    check(
        "Maximum connections",
        1 <= settings.redis_max_connections <= 100,
    )

    check(
        "Socket timeout",
        settings.redis_socket_timeout > 0,
    )

    check(
        "Connection timeout",
        settings.redis_connect_timeout > 0,
    )

    check(
        "Health check interval",
        settings.redis_health_check_interval >= 0,
    )

    check(
        "Default TTL",
        settings.redis_default_ttl > 0,
    )

    client = None

    try:
        client = redis.Redis.from_url(
            settings.redis_url.get_secret_value(),
            max_connections=settings.redis_max_connections,
            socket_timeout=settings.redis_socket_timeout,
            socket_connect_timeout=settings.redis_connect_timeout,
            health_check_interval=(
                settings.redis_health_check_interval
            ),
            decode_responses=True,
        )

        check("Redis server connectivity", await client.ping())

    except Exception as exc:
        check("Redis server connectivity", False)
        print(f"Connection error: {type(exc).__name__}")

    finally:
        if client is not None:
            await client.aclose()

    passed = sum(results)
    failed = len(results) - passed

    print("=" * 55)
    print(f"Total checks : {len(results)}")
    print(f"Passed       : {passed}")
    print(f"Failed       : {failed}")
    print("=" * 55)

    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())