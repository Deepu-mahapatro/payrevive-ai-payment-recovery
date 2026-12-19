"""Verify V2 feature preparation and Redis isolation."""

import asyncio
import argparse
import json

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.cache.redis_client import (
    close_redis_connection,
)

from app.cache.cache_keys import CacheKeys

from app.cache.feature_store_v2 import (
    feature_store_v2,
)

from app.services.feature_service_v2 import (
    feature_service_v2,
)

from app.features.feature_contract_v2 import (
    RAW_FEATURES_V2,
)


async def main(payment_id: str):

    try:

        print("=" * 65)
        print("PAYREVIVE - FEATURE SERVICE V2")
        print("=" * 65)

        async with AsyncSessionLocal() as session:

            result = (
                await feature_service_v2.prepare_features(
                    session,
                    payment_id=payment_id,
                )
            )

        print(json.dumps(result, indent=4))

        assert result["feature_version"] == "2.0.0"

        assert set(result["features"]) == set(
            RAW_FEATURES_V2
        )

        assert result["feature_count"] == 21

        print("[PASSED] V2 feature contract")

        assert result["available_feature_count"] == 16

        assert result["missing_feature_count"] == 5

        print("[PASSED] Cold-start feature availability")

        assert result["recovery_blocked"] is True

        assert (
            result["automatic_payment_retry_allowed"]
            is False
        )

        assert result["manual_review_required"] is True

        print("[PASSED] Recovery safety")

        assert result["cache_stored"] is True, (
            "Redis snapshot was not stored"
        )

        print("[PASSED] Redis snapshot stored")

        cached = await feature_store_v2.get_features(
            payment_id=payment_id,
        )

        assert cached is not None

        assert cached["schema_version"] == "2.0.0"

        assert cached["features"] == result["features"]

        print("[PASSED] Redis snapshot retrieved")

        v1_key = CacheKeys.features(payment_id)

        v2_key = feature_store_v2.key(payment_id)

        assert v1_key != v2_key

        print("[PASSED] V1 and V2 cache isolation")

        ttl = await feature_store_v2.get_ttl(
            payment_id=payment_id,
        )

        assert ttl is not None and ttl > 0

        print("[PASSED] Redis TTL")

        print()
        print("V1 KEY:", v1_key)
        print("V2 KEY:", v2_key)
        print("TTL:", ttl)
        print("Total features:", result["feature_count"])
        print("Available:", result["available_feature_count"])
        print("Unavailable:", result["missing_feature_count"])

        print("=" * 65)
        print("FEATURE SERVICE V2: PASSED")
        print("=" * 65)

    finally:

        try:
            await close_redis_connection()
        finally:
            await close_database_connection()


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--payment-id",
        required=True,
    )

    args = parser.parse_args()

    asyncio.run(main(args.payment_id))
