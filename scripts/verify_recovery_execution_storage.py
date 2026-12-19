"""Verify protected recovery execution persistence."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import asyncio

from copy import deepcopy
from uuid import UUID, uuid4
from unittest.mock import patch, AsyncMock

from sqlalchemy import select

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.db.models.payment import Payment
from app.db.models.recovery_decision import RecoveryDecision

from app.cache.cache_keys import CacheKeys
from app.cache.cache_policy import CacheTTL
from app.cache.redis_client import close_redis_connection

from app.cache.recovery_execution_cache import (
    recovery_execution_cache,
)

from app.core.exceptions import ResourceNotFoundError

from app.repositories.recovery_execution_repository import (
    RecoveryExecutionRepository,
    validate_execution_payload,
    validate_stored_execution,
    SAFETY_FLAGS,
)

from app.services.recovery_execution_storage_service import (
    recovery_execution_storage_service as storage,
)


DEFAULT_PAYMENT_ID = verification_payment_id()


class Verification:

    def __init__(self):

        self.passed = 0
        self.failed = 0

    def check(self, condition, description):

        if condition:

            self.passed += 1
            print(f"[PASSED] {description}")

        else:

            self.failed += 1
            print(f"[FAILED] {description}")

    def summary(self):

        print("\nVERIFICATION SUMMARY")
        print(f"Total checks: {self.passed + self.failed}")
        print(f"Passed: {self.passed}")
        print(f"Failed: {self.failed}")
        print("Skipped: 0")
        print(
            "Status:",
            "PASSED" if self.failed == 0 else "FAILED",
        )


async def get_decision_id(payment_id):

    async with AsyncSessionLocal() as session:

        statement = (
            select(RecoveryDecision.id)
            .join(
                Payment,
                Payment.id == RecoveryDecision.payment_id,
            )
            .where(
                Payment.razorpay_payment_id == payment_id
            )
        )

        decision_id = await session.scalar(statement)

        if decision_id is None:
            raise RuntimeError(
                "Required recovery decision does not exist."
            )

        return decision_id


async def verify_repository(v, payment_id, decision_id):

    async with AsyncSessionLocal() as session:

        repository = RecoveryExecutionRepository(session)

        original = await repository.get_payload(
            payment_id=payment_id
        )

        original_count = await repository.count_executions()

        await session.rollback()

        transaction = await session.begin()

        try:

            result = await storage.persist_in_transaction(
                session,
                payment_id=payment_id,
                decision_id=decision_id,
            )

            payload = result["execution"]

            v.check(
                payload["payment_id"] == payment_id,
                "Repository payment identity",
            )

            v.check(
                payload["decision_id"] == str(decision_id),
                "Repository decision identity",
            )

            v.check(
                payload["execution_source"] == "DATABASE",
                "Database execution source",
            )

            v.check(
                payload["execution_status"] in {
                    "STOPPED",
                    "BLOCKED",
                },
                "Protected execution status",
            )

            v.check(
                payload["payment_link"] is None,
                "No payment link persisted",
            )

            v.check(
                payload["earliest_execution_at"] is None,
                "No execution scheduling",
            )

            v.check(
                payload["created_at"] == payload["updated_at"],
                "Consistent execution timestamps",
            )

            validate_stored_execution(payload)

            v.check(True, "Stored execution validation")

            for flag, expected in SAFETY_FLAGS.items():

                v.check(
                    payload[flag] == expected,
                    f"Safety flag: {flag}",
                )

            repeated = await storage.persist_in_transaction(
                session,
                payment_id=payment_id,
                decision_id=decision_id,
            )

            v.check(
                repeated["created"] is False,
                "Duplicate insertion prevented",
            )

            v.check(
                repeated["execution"]["execution_id"]
                == payload["execution_id"],
                "Duplicate execution identity preserved",
            )

            row = await repository.get_by_id(
                UUID(payload["execution_id"])
            )

            v.check(
                row is not None,
                "Execution UUID lookup",
            )

            row = await repository.get_by_decision_id(
                decision_id
            )

            v.check(
                row is not None,
                "Execution decision lookup",
            )

            row = await repository.get_by_payment_id(
                UUID(payload["internal_payment_id"])
            )

            v.check(
                row is not None,
                "Internal payment lookup",
            )

            response = {
                key: value
                for key, value in payload.items()
                if key not in {
                    "internal_payment_id",
                    "updated_at",
                }
            }

            for flag, expected in SAFETY_FLAGS.items():

                invalid = deepcopy(response)

                invalid[flag] = (
                    not expected
                    if isinstance(expected, bool)
                    else "APPROVED"
                )

                rejected = False

                try:

                    validate_execution_payload(invalid)

                except ValueError:

                    rejected = True

                v.check(
                    rejected,
                    f"Unsafe value rejected: {flag}",
                )

            invalid = deepcopy(response)

            invalid["execution_source"] = (
                "CONTROLLED_SIMULATION"
            )

            rejected = False

            try:

                validate_execution_payload(invalid)

            except ValueError:

                rejected = True

            v.check(
                rejected,
                "Controlled simulation persistence rejected",
            )

        finally:

            await transaction.rollback()

    async with AsyncSessionLocal() as session:

        repository = RecoveryExecutionRepository(session)

        restored = await repository.get_payload(
            payment_id=payment_id
        )

        restored_count = await repository.count_executions()

        v.check(
            restored == original,
            "Rollback preserves original database record",
        )

        v.check(
            restored_count == original_count,
            "Rollback preserves database row count",
        )


async def verify_integration(v, payment_id, decision_id):

    first = await storage.persist_execution(
        payment_id=payment_id,
        decision_id=decision_id,
    )

    execution = first["execution"]

    print("\nExecution ID:", execution["execution_id"])
    print("Decision ID:", execution["decision_id"])
    print("Created:", first["created"])
    print("Execution status:", execution["execution_status"])
    print("Cache stored:", first["cache_stored"])

    v.check(
        first["cache_stored"] is True,
        "Committed execution cached",
    )

    v.check(
        execution["execution_status"] == "STOPPED",
        "Known terminal payment stopped",
    )

    v.check(
        execution["effective_action"] == "STOP_RETRY",
        "Known terminal action preserved",
    )

    v.check(
        execution["outstanding_amount_paise"] == 0,
        "Known outstanding balance preserved",
    )

    results = await asyncio.gather(
        *[
            storage.persist_execution(
                payment_id=payment_id,
                decision_id=decision_id,
            )
            for _ in range(3)
        ]
    )

    for index, result in enumerate(results, start=1):

        v.check(
            result["created"] is False,
            f"Concurrent duplicate prevented: {index}",
        )

        v.check(
            result["execution"] == execution,
            f"Concurrent execution identity: {index}",
        )

    cached = await recovery_execution_cache.get_execution(
        payment_id=payment_id
    )

    v.check(
        cached == execution,
        "Redis and database payloads match",
    )

    ttl = await recovery_execution_cache.get_ttl(
        payment_id=payment_id
    )

    v.check(
        ttl is not None and 0 < ttl <= 300,
        "Execution cache TTL",
    )

    retrieved = await storage.get_execution(
        payment_id=payment_id
    )

    v.check(
        retrieved["source"] == "redis",
        "Validated Redis cache retrieval",
    )

    await storage.invalidate_cache(
        payment_id=payment_id
    )

    cached = await recovery_execution_cache.get_execution(
        payment_id=payment_id
    )

    v.check(
        cached is None,
        "Execution cache invalidation",
    )

    retrieved = await storage.get_execution(
        payment_id=payment_id
    )

    v.check(
        retrieved["source"] == "database",
        "Database fallback after cache invalidation",
    )

    v.check(
        retrieved["execution"] == execution,
        "Database fallback preserves execution",
    )

    cached = await recovery_execution_cache.get_execution(
        payment_id=payment_id
    )

    v.check(
        cached == execution,
        "Cache rebuilt from database",
    )

    with patch.object(
        recovery_execution_cache,
        "get_execution",
        new=AsyncMock(
            side_effect=ConnectionError("Test cache outage")
        ),
    ), patch.object(
        recovery_execution_cache,
        "set_execution",
        new=AsyncMock(
            side_effect=ConnectionError("Test cache outage")
        ),
    ):

        retrieved = await storage.get_execution(
            payment_id=payment_id
        )

        v.check(
            retrieved["source"] == "database",
            "Redis outage database fallback",
        )

        v.check(
            retrieved["execution"] == execution,
            "Redis outage preserves execution",
        )

    rejected = False

    try:

        await storage.persist_execution(
            payment_id=payment_id,
            decision_id=uuid4(),
        )

    except ResourceNotFoundError:

        rejected = True

    v.check(
        rejected,
        "Mismatched decision rejected",
    )

    rejected = False

    try:

        await storage.get_execution(
            payment_id=f"pay_missing_{uuid4().hex}"
        )

    except ResourceNotFoundError:

        rejected = True

    v.check(
        rejected,
        "Unknown execution rejected",
    )

    listing = await storage.list_executions(
        offset=0,
        limit=100,
        execution_status="STOPPED",
    )

    v.check(
        listing["source"] == "database",
        "Execution listing database source",
    )

    v.check(
        any(
            item["execution_id"] == execution["execution_id"]
            for item in listing["items"]
        ),
        "Stored execution appears in listing",
    )

    final = await storage.get_execution(
        payment_id=payment_id
    )

    v.check(
        final["execution"] == execution,
        "Final execution identity unchanged",
    )


async def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--mode",
        choices=["repository", "integration", "all"],
        default="all",
    )

    parser.add_argument(
        "--payment-id",
        default=DEFAULT_PAYMENT_ID,
    )

    args = parser.parse_args()

    v = Verification()

    try:

        decision_id = await get_decision_id(
            args.payment_id
        )

        v.check(
            isinstance(decision_id, UUID),
            "Existing recovery decision available",
        )

        v.check(
            int(CacheTTL.RECOVERY_EXECUTION) == 300,
            "Execution cache expiration policy",
        )

        v.check(
            CacheKeys.recovery_execution(
                args.payment_id
            ).endswith(
                f":recovery_execution:{args.payment_id}"
            ),
            "Execution cache key configuration",
        )

        if args.mode in {"repository", "all"}:

            print("\nREPOSITORY VERIFICATION")

            await verify_repository(
                v,
                args.payment_id,
                decision_id,
            )

        if args.mode in {"integration", "all"}:

            print("\nINTEGRATION VERIFICATION")

            await verify_integration(
                v,
                args.payment_id,
                decision_id,
            )

    except Exception as exc:

        v.check(
            False,
            f"{type(exc).__name__}: {exc}",
        )

        raise

    finally:

        v.summary()

        try:

            await close_redis_connection()

        finally:

            await close_database_connection()

    return 0 if v.failed == 0 else 1


if __name__ == "__main__":

    raise SystemExit(asyncio.run(main()))