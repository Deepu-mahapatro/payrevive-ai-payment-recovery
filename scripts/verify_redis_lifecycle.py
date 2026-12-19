"""Verify Redis startup, shutdown and failure handling."""

import asyncio
from unittest.mock import AsyncMock, patch

from app.main import app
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
    print("REDIS LIFECYCLE VERIFICATION")
    print("=" * 55)

    try:
        # Verify normal application startup
        async with app.router.lifespan_context(app):

            check(
                "Application startup successful",
                True,
            )

            check(
                "Redis startup state available",
                app.state.redis_available is True,
            )

            check(
                "Redis connection active",
                await check_redis_connection(),
            )

            client = get_redis_client()

            check(
                "Shared Redis client reused",
                client is get_redis_client(),
            )

            check(
                "Redis PING successful",
                await client.ping(),
            )

        # Verify application shutdown
        check(
            "Application shutdown successful",
            True,
        )

        check(
            "Redis shutdown state updated",
            app.state.redis_available is False,
        )

        new_client = get_redis_client()

        check(
            "Redis client recreated after shutdown",
            new_client is not client,
        )

        await close_redis_connection()

        # Simulate Redis connection failure
        with patch(
            "app.main.check_redis_connection",
            new_callable=AsyncMock,
            return_value=False,
        ):
            async with app.router.lifespan_context(app):

                check(
                    "Application starts without Redis",
                    True,
                )

                check(
                    "Redis unavailable state recorded",
                    app.state.redis_available is False,
                )

        check(
            "Degraded mode shutdown successful",
            app.state.redis_available is False,
        )

    except Exception as exc:
        check(
            f"Unexpected error: {type(exc).__name__}",
            False,
        )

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