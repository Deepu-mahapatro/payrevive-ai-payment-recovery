
"""Verify Redis key naming and expiration policies."""

import asyncio
from uuid import uuid4

from app.cache.cache_keys import CacheKeys
from app.cache.cache_policy import CacheTTL, get_default_ttl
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
    print("CACHE KEY AND TTL POLICY VERIFICATION")
    print("=" * 55)

    environment = get_api_settings().app_environment
    prefix = f"payment_recovery:{environment}"

    identifier = f"TEST_{uuid4().hex}"

    categories = [
        ("order", CacheKeys.order(identifier), CacheTTL.ORDER),
        ("payment", CacheKeys.payment(identifier), CacheTTL.PAYMENT),
        ("downtime", CacheKeys.downtime(identifier), CacheTTL.DOWNTIME),
        ("features", CacheKeys.features(identifier), CacheTTL.FEATURES),
        ("prediction", CacheKeys.prediction(identifier), CacheTTL.PREDICTION),
    ]

    keys = [key for _, key, _ in categories]

    try:

        # Verify key naming
        for category, key, _ in categories:
            check(
                f"{category} key naming",
                key == f"{prefix}:{category}:{identifier}",
            )

        check(
            "All category keys are unique",
            len(set(keys)) == len(keys),
        )

        # Verify TTL policies
        check("Order TTL", CacheTTL.ORDER == 300)
        check("Payment TTL", CacheTTL.PAYMENT == 60)
        check("Downtime TTL", CacheTTL.DOWNTIME == 60)
        check("Features TTL", CacheTTL.FEATURES == 900)
        check("Prediction TTL", CacheTTL.PREDICTION == 300)

        check(
            "Default TTL configuration",
            get_default_ttl() > 0,
        )

        # Verify invalid identifiers
        for invalid in ["", "invalid:key", "invalid key", "*"]:

            try:
                CacheKeys.payment(invalid)
                check(f"Reject identifier {invalid!r}", False)

            except ValueError:
                check(f"Reject identifier {invalid!r}", True)

        # Verify actual Redis storage and TTL
        for category, key, policy in categories:

            data = {"category": category, "test": True}

            check(
                f"{category} cache storage",
                await cache_service.set(
                    key, data, ttl=int(policy)
                ),
            )

            check(
                f"{category} cache retrieval",
                await cache_service.get(key) == data,
            )

            ttl = await cache_service.get_ttl(key)

            check(
                f"{category} TTL applied",
                ttl is not None and 0 < ttl <= int(policy),
            )

    except Exception as exc:
        check(
            f"Unexpected error: {type(exc).__name__}",
            False,
        )

    finally:
        try:
            client = get_redis_client()

            await client.delete(*keys)

            check(
                "Test data cleanup",
                await client.exists(*keys) == 0,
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