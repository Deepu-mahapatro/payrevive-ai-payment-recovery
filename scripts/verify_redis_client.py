"""Verify asynchronous Redis client operations."""

import asyncio
from uuid import uuid4

from app.cache.redis_client import (
    get_redis_client,
    check_redis_connection,
    close_redis_connection,
)


async def main():
    results = []

    def check(name, condition):
        results.append(bool(condition))
        status = "PASSED" if condition else "FAILED"
        print(f"[{status}] {name}")

    print("=" * 55)
    print("ASYNC REDIS CLIENT VERIFICATION")
    print("=" * 55)

    key = f"payment_recovery:test:{uuid4().hex}"

    client = None

    try:
        client = get_redis_client()

        check("Redis client initialized", client is not None)

        check(
            "Shared client reused",
            client is get_redis_client(),
        )

        check(
            "Redis connection available",
            await check_redis_connection(),
        )

        check(
            "Redis PING operation",
            await client.ping(),
        )

        check(
            "Redis SET operation",
            await client.set(key, "Redis Working", ex=60),
        )

        check(
            "Redis GET operation",
            await client.get(key) == "Redis Working",
        )

        ttl = await client.ttl(key)

        check(
            "Redis TTL operation",
            0 < ttl <= 60,
        )

        check(
            "Redis EXISTS operation",
            await client.exists(key) == 1,
        )

        check(
            "Redis DELETE operation",
            await client.delete(key) == 1,
        )

        check(
            "Deleted key unavailable",
            await client.get(key) is None,
        )

        await close_redis_connection()

        new_client = get_redis_client()

        check(
            "Redis client recreated after closure",
            new_client is not client,
        )

        check(
            "Redis reconnection successful",
            await check_redis_connection(),
        )

    except Exception as exc:
        check(
            f"Unexpected error: {type(exc).__name__}",
            False,
        )

    finally:
        try:
            await get_redis_client().delete(key)
        except Exception:
            check("Test key cleanup", False)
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