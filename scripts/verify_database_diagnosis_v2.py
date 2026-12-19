"""Verify PostgreSQL-to-Model-V2 diagnosis."""

import asyncio
import json
import argparse
import time

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.features.database_features_v2 import (
    extract_database_features_v2,
)

from app.features.feature_contract_v2 import (
    RAW_FEATURES_V2,
)

from app.ml.diagnosis_v2 import diagnose_v2

async def main(payment_id):

    print("=" * 70)
    print("PAYREVIVE - DATABASE DIAGNOSIS V2")
    print("=" * 70)

    try:

        async with AsyncSessionLocal() as session:

            features = await extract_database_features_v2(
                session,
                payment_id=payment_id,
            )

        print("\nPAYMENT ID:", payment_id)

        print("\nDATABASE FEATURES")

        print(json.dumps(
            features,
            indent=4,
            allow_nan=False,
        ))

        assert list(features) == RAW_FEATURES_V2

        print("\n[PASSED] Feature contract")

        available = sum(
            value is not None
            for value in features.values()
        )

        print("Feature keys:", len(features))
        print("Non-null values:", available)
        print("Unavailable values:", len(features) - available)

        start = time.perf_counter()

        diagnosis = diagnose_v2(
            payment_id=payment_id,
            features=features,
            include_shap=True,
        )

        latency = (
            time.perf_counter() - start
        ) * 1000

        print("\nMODEL V2 DIAGNOSIS")

        print(json.dumps(
            diagnosis,
            indent=4,
            allow_nan=False,
        ))

        print("\nTotal diagnosis time:",
              round(latency, 2), "ms")

        assert diagnosis["model_version"] == "2.0.0"

        assert diagnosis["recovery_blocked"] is True

        assert diagnosis[
            "automatic_payment_retry_allowed"
        ] is False

        assert diagnosis["manual_review_required"] is True

        print("[PASSED] Recovery safety")

        if diagnosis["predicted_cause"] is None:

            print("\nStatus: BLOCKED")

            print(
                diagnosis["recovery_block_reasons"]
            )

            return 1

        assert diagnosis["confidence"] is not None

        assert diagnosis["diagnosis_status"] == (
            "REQUIRES_VERIFICATION"
        )

        explanation = diagnosis.get("explanation")

        assert explanation is not None

        assert explanation["status"] == "AVAILABLE"

        print("[PASSED] Database diagnosis")
        print("[PASSED] Calibrated confidence")
        print("[PASSED] SHAP explanation")

        print("\n" + "=" * 70)
        print("DATABASE DIAGNOSIS V2: PASSED")
        print("Automatic recovery: NOT APPROVED")
        print("=" * 70)

        return 0

    finally:

        await close_database_connection()

if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--payment-id",
        required=True,
    )

    args = parser.parse_args()

    raise SystemExit(
        asyncio.run(main(args.payment_id))
    )