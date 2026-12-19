"""Verify feature extraction, Redis storage and task integration."""

import asyncio
import sys

from sqlalchemy import select

from app.db.models.payment import Payment

from app.db.session import (
    AsyncSessionLocal,
    check_database_connection,
    close_database_connection,
)

from app.cache.redis_client import (
    close_redis_connection,
)

from app.cache.feature_store import (
    feature_store,
)

from app.features.feature_schema import (
    validate_schema_contract,
    get_missing_features,
)

from app.ml.feature_engineering import (
    RAW_FEATURES,
    SELECTED_FEATURES,
    ENGINEERED_FEATURES,
)

from app.services.task_service import (
    task_service,
)

from app.workers.celery_app import (
    celery_app,
)

from app.messaging.queue_config import (
    PROCESS_PAYMENT_FAILURE_TASK,
)


class ReadinessVerifier:

    def __init__(self):

        self.passed = 0
        self.failed = 0
        self.skipped = 0

    def check(
        self,
        name: str,
        condition: bool,
    ) -> None:

        if condition:

            self.passed += 1

            print(f"[PASSED] {name}")

        else:

            self.failed += 1

            print(f"[FAILED] {name}")

    def skip(
        self,
        name: str,
        reason: str,
    ) -> None:

        self.skipped += 1

        print(f"[SKIPPED] {name}: {reason}")

    def summary(self) -> bool:

        print("\n" + "=" * 65)

        print("FEATURE READINESS SUMMARY")

        print("=" * 65)

        print("Passed:", self.passed)

        print("Failed:", self.failed)

        print("Skipped:", self.skipped)

        print(
            "Total checks:",
            self.passed + self.failed + self.skipped,
        )

        ready = (
            self.failed == 0
            and self.skipped == 0
        )

        if ready:

            print(
                "Feature infrastructure readiness: PASSED"
            )

        else:

            print(
                "Feature infrastructure readiness: INCOMPLETE"
            )

        print(
            "Automatic recovery deployment: NOT APPROVED"
        )

        print("=" * 65)

        return ready


def verify_feature_contract(
    verifier: ReadinessVerifier,
) -> None:

    print("\nFEATURE CONTRACT VERIFICATION")

    print("-" * 65)

    validate_schema_contract()

    verifier.check(
        "Feature schema contract",
        True,
    )

    verifier.check(
        "Raw feature count",
        len(RAW_FEATURES) == 14,
    )

    verifier.check(
        "Selected feature count",
        len(SELECTED_FEATURES) == 18,
    )

    verifier.check(
        "Engineered feature count",
        len(ENGINEERED_FEATURES) == 4,
    )

    verifier.check(
        "Unique raw feature names",
        len(set(RAW_FEATURES)) == 14,
    )

    verifier.check(
        "Unique selected feature names",
        len(set(SELECTED_FEATURES)) == 18,
    )


async def get_failed_payment_id() -> str | None:

    async with AsyncSessionLocal() as session:

        result = await session.execute(

            select(Payment.razorpay_payment_id)

            .where(
                Payment.status == "failed"
            )

            .order_by(
                Payment.razorpay_created_at.desc()
            )

            .limit(1)
        )

        return result.scalar_one_or_none()


async def verify_live_features(
    verifier: ReadinessVerifier,
) -> None:

    print("\nLIVE FEATURE VERIFICATION")

    print("-" * 65)

    database_connected = (
        await check_database_connection()
    )

    verifier.check(
        "PostgreSQL connection",
        database_connected is True,
    )

    if not database_connected:

        verifier.skip(
            "Live feature verification",
            "Database unavailable",
        )

        return

    payment_id = await get_failed_payment_id()

    if payment_id is None:

        verifier.skip(
            "Live feature verification",
            "No failed payment records available",
        )

        return

    print("Payment ID:", payment_id)

    result = await task_service.process_payment_failure(

        payment_id=payment_id,
    )

    verifier.check(
        "Payment task preparation",
        result.get("status") == "prepared",
    )

    feature_data = result.get("feature_data")

    verifier.check(
        "Feature pipeline response",
        isinstance(feature_data, dict),
    )

    if not isinstance(feature_data, dict):

        return

    features = feature_data["features"]

    missing_features = get_missing_features(
        features
    )

    unavailable_reasons = feature_data[
        "unavailable_reasons"
    ]

    verifier.check(
        "Complete raw feature coverage",
        set(features) == set(RAW_FEATURES),
    )

    verifier.check(
        "Raw feature ordering",
        tuple(features) == RAW_FEATURES,
    )

    verifier.check(
        "Total feature count",
        feature_data["total_features"] == 14,
    )

    verifier.check(
        "Feature availability accounting",
        (
            feature_data["available_features"]
            + feature_data["missing_feature_count"]
        ) == 14,
    )

    verifier.check(
        "Missing feature count consistency",
        len(missing_features)
        == feature_data["missing_feature_count"],
    )

    verifier.check(
        "Unavailable reason coverage",
        set(unavailable_reasons)
        == set(missing_features),
    )

    verifier.check(
        "Unavailable reason validity",
        all(
            isinstance(reason, str)
            and bool(reason.strip())
            for reason in unavailable_reasons.values()
        ),
    )

    verifier.check(
        "Feature completeness consistency",
        feature_data["is_complete"]
        == (len(missing_features) == 0),
    )

    if missing_features:

        verifier.check(
            "Incomplete feature schema protection",
            feature_data["is_schema_valid"] is False,
        )

        verifier.check(
            "Incomplete diagnosis protection",
            result.get("diagnosis_status")
            == "blocked_incomplete_features",
        )

    else:

        verifier.check(
            "Complete feature schema validation",
            feature_data["is_schema_valid"] is True,
        )

        verifier.check(
            "Model integration boundary",
            result.get("diagnosis_status")
            == "pending_model_integration",
        )

    verifier.check(
        "Automatic recovery protection",
        result.get("recovery_blocked") is True,
    )

    recovery_reasons = result.get(
        "recovery_block_reasons",
        [],
    )

    verifier.check(
        "Recovery approval protection",
        "AUTOMATIC_RECOVERY_NOT_APPROVED"
        in recovery_reasons,
    )

    if feature_data["order_status"] == "paid":

        verifier.check(
            "Paid order recovery protection",
            "ORDER_ALREADY_PAID"
            in recovery_reasons,
        )

    else:

        verifier.skip(
            "Paid order recovery protection",
            "Selected payment has no paid order",
        )

    if (
        result["payment_context"]["order_amount_due"]
        == 0
    ):

        verifier.check(
            "Outstanding amount protection",
            "NO_OUTSTANDING_ORDER_AMOUNT"
            in recovery_reasons,
        )

    else:

        verifier.skip(
            "Outstanding amount protection",
            "Selected order has no confirmed zero balance",
        )

    print("\nREDIS FEATURE STORE VERIFICATION")

    print("-" * 65)

    verifier.check(
        "Redis feature storage",
        feature_data["cache_stored"] is True,
    )

    cached = await feature_store.get_features(

        payment_id=payment_id,
    )

    verifier.check(
        "Redis feature retrieval",
        cached is not None,
    )

    if cached is not None:

        verifier.check(
            "Cached payment identity",
            cached.payment_id == payment_id,
        )

        verifier.check(
            "Cached feature consistency",
            cached.get_ordered_features() == features,
        )

        verifier.check(
            "Cached unavailable reason consistency",
            cached.unavailable_reasons
            == unavailable_reasons,
        )

        verifier.check(
            "Cached feature expiration protection",
            cached.is_expired is False,
        )

    ttl = await feature_store.get_ttl(

        payment_id=payment_id,
    )

    verifier.check(
        "Redis feature TTL",
        isinstance(ttl, int)
        and 0 < ttl <= 900,
    )

    print("\nLIVE FEATURE AVAILABILITY")

    print("-" * 65)

    print(
        "Total features:",
        feature_data["total_features"],
    )

    print(
        "Available features:",
        feature_data["available_features"],
    )

    print(
        "Unavailable features:",
        feature_data["missing_feature_count"],
    )

    print(
        "Schema valid:",
        feature_data["is_schema_valid"],
    )

    print(
        "Diagnosis status:",
        result["diagnosis_status"],
    )

    print(
        "Recovery blocked:",
        result["recovery_blocked"],
    )

    print("\nFEATURE VALUES")

    for name in RAW_FEATURES:

        value = features[name]

        if value is None:

            print(
                f"{name}: UNAVAILABLE "
                f"({unavailable_reasons[name]})"
            )

        else:

            print(f"{name}: {value}")

    print("\nRECOVERY BLOCK REASONS")

    for reason in recovery_reasons:

        print(reason)


def verify_celery_configuration(
    verifier: ReadinessVerifier,
) -> None:

    print("\nCELERY CONFIGURATION VERIFICATION")

    print("-" * 65)

    celery_app.loader.import_default_modules()

    task = celery_app.tasks.get(
        PROCESS_PAYMENT_FAILURE_TASK
    )

    verifier.check(
        "Celery payment task registration",
        task is not None,
    )

    if task is None:

        return

    verifier.check(
        "Celery late acknowledgement",
        task.acks_late is True,
    )

    verifier.check(
        "Celery worker loss protection",
        task.reject_on_worker_lost is True,
    )

    verifier.check(
        "Celery result configuration",
        task.ignore_result is True,
    )

    verifier.check(
        "Celery delivery retry configuration",
        task.max_retries == 20,
    )


async def main() -> bool:

    verifier = ReadinessVerifier()

    print("=" * 65)

    print("AI PAYMENT RECOVERY - FEATURE READINESS")

    print("=" * 65)

    try:

        verify_feature_contract(
            verifier
        )

        await verify_live_features(
            verifier
        )

        verify_celery_configuration(
            verifier
        )

    except Exception as exc:

        verifier.check(
            f"Verification execution ({type(exc).__name__})",
            False,
        )

        print(
            "Verification terminated due to an unexpected error."
        )

    finally:

        try:

            await close_redis_connection()

        finally:

            await close_database_connection()

    return verifier.summary()


if __name__ == "__main__":

    success = asyncio.run(main())

    sys.exit(0 if success else 1)