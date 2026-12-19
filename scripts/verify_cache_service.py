"""Verify Redis cache operations and failure handling."""

import asyncio
from unittest.mock import patch
from uuid import uuid4

from redis.exceptions import ConnectionError

from app.cache.cache_service import cache_service
from app.cache.redis_client import (
    get_redis_client,
    close_redis_connection,
)
from app.core.config import get_api_settings


async def main():
    results = []

    def check(name, condition):
        results.append(bool(condition))
        status = "PASSED" if condition else "FAILED"
        print(f"[{status}] {name}")

    print("=" * 55)
    print("CACHE SERVICE VERIFICATION")
    print("=" * 55)

    key = f"payment_recovery:test:cache:{uuid4().hex}"

    test_data = {
        "payment_id": "pay_TEST123",
        "amount": 50000,
        "status": "failed",
        "captured": False,
    }

    try:
        # Verify missing key
        check(
            "Missing key returns None",
            await cache_service.get(key) is None,
        )

        # Verify string storage
        check(
            "Cache SET operation",
            await cache_service.set(
                key, "Redis Working", ttl=60
            ),
        )

        check(
            "Cache GET operation",
            await cache_service.get(key) == "Redis Working",
        )

        check(
            "Cache EXISTS operation",
            await cache_service.exists(key),
        )

        # Verify structured data
        check(
            "Dictionary storage",
            await cache_service.set(key, test_data, ttl=60),
        )

        check(
            "Dictionary retrieval",
            await cache_service.get(key) == test_data,
        )

        # Verify list storage
        check(
            "List storage",
            await cache_service.set(key, [1, 2, 3], ttl=60),
        )

        check(
            "List retrieval",
            await cache_service.get(key) == [1, 2, 3],
        )

        # Verify default TTL
        check(
            "Default TTL storage",
            await cache_service.set(key, test_data),
        )

        default_ttl = get_api_settings().redis_default_ttl
        ttl = await cache_service.get_ttl(key)

        check(
            "Default TTL applied",
            ttl is not None and 0 < ttl <= default_ttl,
        )

        # Verify expiration update
        check(
            "TTL update successful",
            await cache_service.expire(key, 120),
        )

        ttl = await cache_service.get_ttl(key)

        check(
            "Updated TTL verified",
            ttl is not None and 0 < ttl <= 120,
        )

        # Verify deletion
        check(
            "Cache DELETE operation",
            await cache_service.delete(key),
        )

        check(
            "Deleted key unavailable",
            not await cache_service.exists(key),
        )

        check(
            "Missing key TTL",
            await cache_service.get_ttl(key) == -2,
        )

        # Verify automatic expiration
        check(
            "Short TTL storage",
            await cache_service.set(key, "temporary", ttl=1),
        )

        await asyncio.sleep(1.2)

        check(
            "Automatic expiration",
            await cache_service.get(key) is None,
        )

        # Verify invalid TTL rejection
        try:
            await cache_service.set(key, "invalid", ttl=0)
            check("Invalid TTL rejected", False)

        except ValueError:
            check("Invalid TTL rejected", True)

        # Simulate Redis connection failure
        with patch(
            "app.cache.cache_service.get_redis_client",
            side_effect=ConnectionError("Simulated failure"),
        ):
            check(
                "Cache read failure handled",
                await cache_service.get(key) is None,
            )

            check(
                "Cache write failure handled",
                not await cache_service.set(key, test_data),
            )

            check(
                "Cache deletion failure handled",
                not await cache_service.delete(key),
            )

            check(
                "Cache existence failure handled",
                not await cache_service.exists(key),
            )

            check(
                "Cache expiration failure handled",
                not await cache_service.expire(key, 60),
            )

            check(
                "Cache TTL failure handled",
                await cache_service.get_ttl(key) is None,
            )

    except Exception as exc:
        check(
            f"Unexpected error: {type(exc).__name__}",
            False,
        )

    finally:
        try:
            client = get_redis_client()
            await client.delete(key)

            check(
                "Test data cleanup",
                await client.exists(key) == 0,
            )

        except Exception:
            check("Test data cleanup", False)

        finally:
            await close_redis_connection()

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