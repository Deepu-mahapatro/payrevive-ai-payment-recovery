"""Verify recovery decision persistence and caching."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import asyncio
import json
import sys

from copy import deepcopy
from uuid import UUID, uuid4

from sqlalchemy import select

from app.core.exceptions import ResourceNotFoundError

from app.db.models import (
    Payment,
    Prediction,
)

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.cache.cache_keys import CacheKeys

from app.cache.cache_service import cache_service

from app.cache.redis_client import (
    check_redis_connection,
    close_redis_connection,
)

from app.cache.recovery_decision_cache import (
    RECOVERY_DECISION_CACHE_VERSION,
    RECOVERY_DECISION_CACHE_TTL,
    recovery_decision_cache,
)

from app.repositories.recovery_decision_repository import (
    RecoveryDecisionRepository,
    SAFETY_FLAGS,
    validate_decision_payload,
)

from app.services.recovery_decision_service import (
    recovery_decision_service,
)

from app.services.recovery_decision_storage_service import (
    recovery_decision_storage_service,
)


DEFAULT_PAYMENT_ID = verification_payment_id()


class VerificationReport:

    def __init__(self):

        self.passed = 0

        self.failed = 0

    def check(self, name, condition):

        if condition:

            self.passed += 1

            print(f"[PASSED] {name}")

        else:

            self.failed += 1

            print(f"[FAILED] {name}")

    def require(self, name, condition):

        self.check(name, condition)

        if not condition:

            raise RuntimeError(
                f"Required check failed: {name}"
            )

    def expect_error(
        self,
        name,
        function,
        error_type=ValueError,
    ):

        try:

            function()

        except error_type:

            self.check(name, True)

        else:

            self.check(name, False)

    async def expect_async_error(
        self,
        name,
        function,
        error_type=ValueError,
    ):

        try:

            await function()

        except error_type:

            self.check(name, True)

        else:

            self.check(name, False)

    def summary(self):

        total = self.passed + self.failed

        success = (
            total > 0
            and self.failed == 0
        )

        print("\n" + "=" * 70)

        print(
            "RECOVERY DECISION STORAGE "
            "VERIFICATION SUMMARY"
        )

        print("=" * 70)

        print("Total checks:", total)

        print("Passed:", self.passed)

        print("Failed:", self.failed)

        print("Skipped: 0")

        print(
            "Final status:",
            "PASSED" if success else "FAILED",
        )

        return 0 if success else 1


def verify_safety(
    report,
    payload,
    prefix,
):

    for field, expected in SAFETY_FLAGS.items():

        value = payload.get(field)

        if isinstance(expected, bool):

            valid = value is expected

        else:

            valid = value == expected

        report.check(
            f"{prefix}: {field}",
            valid,
        )


async def get_live_response(
    payment_id,
):

    async with AsyncSessionLocal() as session:

        response = (
            await recovery_decision_service
            .decide_payment(
                session,
                payment_id=payment_id,
            )
        )

        return response.model_dump(
            mode="json"
        )


async def verify_repository(
    report,
    payment_id,
):

    payload = await get_live_response(
        payment_id
    )

    report.require(
        "Live decision is terminal",
        payload["selected_action"] == "STOP_RETRY"
        and payload["eligibility_status"]
        == "TERMINAL",
    )

    validate_decision_payload(payload)

    report.check(
        "Live payload validation",
        True,
    )

    verify_safety(
        report,
        payload,
        "Live decision",
    )

    invalid_cases = [
        (
            "Simulation source rejected",
            {
                "decision_source": (
                    "CONTROLLED_SIMULATION"
                )
            },
        ),
        (
            "Invalid payment identifier rejected",
            {"payment_id": "invalid"},
        ),
        (
            "Invalid decision UUID rejected",
            {"decision_id": "invalid"},
        ),
        (
            "Unknown action rejected",
            {"selected_action": "UNKNOWN"},
        ),
        (
            "Unknown status rejected",
            {"decision_status": "UNKNOWN"},
        ),
        (
            "Negative amount rejected",
            {"payment_amount_paise": -1},
        ),
        (
            "Invalid currency rejected",
            {"currency": "inr"},
        ),
        (
            "Invalid confidence rejected",
            {"diagnosis_confidence": 1.5},
        ),
        (
            "Invalid probability rejected",
            {"sampled_probability": -0.1},
        ),
        (
            "Invalid posterior rejected",
            {"posterior_mean": 1.5},
        ),
        (
            "Negative latency rejected",
            {"latency_ms": -1},
        ),
        (
            "Infinite latency rejected",
            {"latency_ms": float("inf")},
        ),
        (
            "NaN latency rejected",
            {"latency_ms": float("nan")},
        ),
        (
            "Invalid explanation rejected",
            {"explanation": []},
        ),
        (
            "Invalid eligible actions rejected",
            {"eligible_actions": []},
        ),
        (
            "Duplicate eligible actions rejected",
            {
                "eligible_actions": [
                    "STOP_RETRY",
                    "STOP_RETRY",
                ]
            },
        ),
        (
            "Unexpected context rejected",
            {"context": {"test": "value"}},
        ),
        (
            "Unexpected action scores rejected",
            {"action_scores": [{"score": 0.9}]},
        ),
        (
            "Live recommendation rejected",
            {
                "decision_status": (
                    "RECOVERY_RECOMMENDED"
                )
            },
        ),
        (
            "Inconsistent terminal action rejected",
            {
                "selected_action": "MANUAL_REVIEW",
                "eligible_actions": ["MANUAL_REVIEW"],
            },
        ),
    ]

    for name, changes in invalid_cases:

        invalid = deepcopy(payload)

        invalid.update(changes)

        report.expect_error(
            name,
            lambda: validate_decision_payload(
                invalid
            ),
        )

    for field, expected in SAFETY_FLAGS.items():

        invalid = deepcopy(payload)

        invalid[field] = (
            not expected
            if isinstance(expected, bool)
            else "APPROVED"
        )

        report.expect_error(
            f"Unsafe {field} rejected",
            lambda: validate_decision_payload(
                invalid
            ),
        )

    missing = deepcopy(payload)

    missing.pop("explanation")

    report.expect_error(
        "Missing required field rejected",
        lambda: validate_decision_payload(
            missing
        ),
    )

    unexpected = deepcopy(payload)

    unexpected["unknown_field"] = True

    report.expect_error(
        "Unexpected field rejected",
        lambda: validate_decision_payload(
            unexpected
        ),
    )

    async with AsyncSessionLocal() as session:

        repository = RecoveryDecisionRepository(
            session
        )

        before_count = (
            await repository.count_decisions()
        )

        existing = await repository.get_payload(
            payment_id=payment_id
        )

        original_id = (
            existing["decision_id"]
            if existing is not None
            else None
        )

        try:

            payment = await session.scalar(
                select(Payment).where(
                    Payment.razorpay_payment_id
                    == payment_id
                )
            )

            report.require(
                "Existing payment found",
                payment is not None,
            )

            prediction = await session.scalar(
                select(Prediction).where(
                    Prediction.payment_id
                    == payment.id
                )
            )

            report.require(
                "Existing prediction found",
                prediction is not None,
            )

            decision = await repository.save(
                payment_id=payment_id,
                payload=payload,
            )

            decision_id = decision.id

            report.check(
                "Repository save successful",
                decision_id is not None,
            )

            report.check(
                "Internal payment identity preserved",
                decision.payment_id == payment.id,
            )

            report.check(
                "Prediction identity preserved",
                decision.prediction_id
                == prediction.id,
            )

            report.check(
                "Stored recovery action",
                decision.selected_action
                == "STOP_RETRY",
            )

            report.check(
                "Stored outstanding amount",
                decision.outstanding_amount_paise
                == 0,
            )

            by_id = await repository.get_by_id(
                decision_id
            )

            report.check(
                "Retrieve by decision UUID",
                by_id is not None
                and by_id.id == decision_id,
            )

            by_payment = (
                await repository.get_by_payment_id(
                    payment.id
                )
            )

            report.check(
                "Retrieve by internal payment UUID",
                by_payment is not None
                and by_payment.id == decision_id,
            )

            by_razorpay = (
                await repository.get_by_razorpay_id(
                    payment_id
                )
            )

            report.check(
                "Retrieve by Razorpay payment ID",
                by_razorpay is not None
                and by_razorpay.id == decision_id,
            )

            stored = await repository.get_payload(
                payment_id=payment_id
            )

            report.require(
                "Decision serialization successful",
                stored is not None,
            )

            report.check(
                "Serialized payment ID",
                stored["payment_id"] == payment_id,
            )

            report.check(
                "Serialized internal payment UUID",
                stored["internal_payment_id"]
                == str(payment.id),
            )

            report.check(
                "Serialized prediction UUID",
                stored["prediction_id"]
                == str(prediction.id),
            )

            report.check(
                "JSON serialization successful",
                bool(
                    json.dumps(
                        stored,
                        allow_nan=False,
                    )
                ),
            )

            verify_safety(
                report,
                stored,
                "Stored decision",
            )

            duplicate = deepcopy(payload)

            duplicate["decision_id"] = str(
                uuid4()
            )

            duplicate_decision = (
                await repository.save(
                    payment_id=payment_id,
                    payload=duplicate,
                )
            )

            report.check(
                "Duplicate returns original decision",
                duplicate_decision.id == decision_id,
            )

            expected_count = (
                before_count
                if original_id is not None
                else before_count + 1
            )

            report.check(
                "Duplicate does not increase row count",
                await repository.count_decisions()
                == expected_count,
            )

            mismatch_cases = [
                (
                    "Prediction mismatch rejected",
                    {
                        "prediction_id": str(
                            uuid4()
                        )
                    },
                ),
                (
                    "Missing prediction identity rejected",
                    {"prediction_id": None},
                ),
                (
                    "Order identity mismatch rejected",
                    {"order_id": "order_invalid"},
                ),
                (
                    "Payment amount mismatch rejected",
                    {
                        "payment_amount_paise": (
                            payment.amount + 1
                        )
                    },
                ),
                (
                    "Outstanding amount mismatch rejected",
                    {"outstanding_amount_paise": 1},
                ),
                (
                    "Diagnosis status mismatch rejected",
                    {"diagnosis_status": "ACCEPTED"},
                ),
                (
                    "Prediction model mismatch rejected",
                    {"model_version": "invalid"},
                ),
                (
                    "Currency mismatch rejected",
                    {"currency": "USD"},
                ),
            ]

            for name, changes in mismatch_cases:

                invalid = deepcopy(payload)

                invalid.update(changes)

                await report.expect_async_error(
                    name,
                    lambda: repository.save(
                        payment_id=payment_id,
                        payload=invalid,
                    ),
                )

            await report.expect_async_error(
                "Mismatched payment ID rejected",
                lambda: repository.save(
                    payment_id="pay_invalid",
                    payload=payload,
                ),
            )

            unknown_payment = (
                "pay_" + uuid4().hex
            )

            unknown_payload = deepcopy(payload)

            unknown_payload["payment_id"] = (
                unknown_payment
            )

            await report.expect_async_error(
                "Unknown payment rejected",
                lambda: repository.save(
                    payment_id=unknown_payment,
                    payload=unknown_payload,
                ),
                ResourceNotFoundError,
            )

            items = await repository.list_decisions(
                limit=1
            )

            report.check(
                "Pagination limit enforced",
                len(items) == 1,
            )

            filtered = (
                await repository.list_decisions(
                    decision_status="STOP_RETRY",
                    selected_action="STOP_RETRY",
                    limit=100,
                )
            )

            report.check(
                "Status and action filtering",
                bool(filtered)
                and all(
                    item["decision_status"]
                    == "STOP_RETRY"
                    and item["selected_action"]
                    == "STOP_RETRY"
                    for item in filtered
                ),
            )

            filtered_count = (
                await repository.count_decisions(
                    decision_status="STOP_RETRY",
                    selected_action="STOP_RETRY",
                )
            )

            report.check(
                "Filtered count consistent",
                filtered_count >= len(filtered),
            )

            await report.expect_async_error(
                "Invalid offset rejected",
                lambda: repository.list_decisions(
                    offset=-1
                ),
            )

            await report.expect_async_error(
                "Invalid limit rejected",
                lambda: repository.list_decisions(
                    limit=101
                ),
            )

            await report.expect_async_error(
                "Invalid status filter rejected",
                lambda: repository.list_decisions(
                    decision_status="UNKNOWN"
                ),
            )

            await report.expect_async_error(
                "Invalid action filter rejected",
                lambda: repository.list_decisions(
                    selected_action="UNKNOWN"
                ),
            )

            report.check(
                "Unknown decision UUID returns none",
                await repository.get_by_id(
                    uuid4()
                ) is None,
            )

        finally:

            await session.rollback()

            report.check(
                "Repository transaction rolled back",
                not session.in_transaction(),
            )

    async with AsyncSessionLocal() as session:

        repository = RecoveryDecisionRepository(
            session
        )

        report.check(
            "Repository verification persisted no rows",
            await repository.count_decisions()
            == before_count,
        )

        existing = await repository.get_payload(
            payment_id=payment_id
        )

        report.check(
            "Original decision state preserved",
            (
                existing["decision_id"]
                if existing is not None
                else None
            ) == original_id,
        )


async def verify_persistence(
    report,
    payment_id,
):

    async with AsyncSessionLocal() as session:

        repository = RecoveryDecisionRepository(
            session
        )

        existing = await repository.get_payload(
            payment_id=payment_id
        )

    first = (
        await recovery_decision_storage_service
        .persist_decision(
            payment_id=payment_id
        )
    )

    report.check(
        "Persistence result source",
        first["source"] == "database",
    )

    report.check(
        "Creation flag correct",
        first["created"] is (
            existing is None
        ),
    )

    report.require(
        "Committed decision cached",
        first["cache_stored"] is True,
    )

    decision = first["decision"]

    decision_id = decision["decision_id"]

    async with AsyncSessionLocal() as session:

        repository = RecoveryDecisionRepository(
            session
        )

        committed = await repository.get_payload(
            payment_id=payment_id
        )

        report.require(
            "Decision committed to PostgreSQL",
            committed == decision,
        )

        stored = await repository.get_by_id(
            UUID(decision_id)
        )

        report.check(
            "Committed UUID lookup successful",
            stored is not None,
        )

    second = (
        await recovery_decision_storage_service
        .persist_decision(
            payment_id=payment_id
        )
    )

    report.check(
        "Repeated persistence is idempotent",
        second["created"] is False
        and second["decision"]["decision_id"]
        == decision_id,
    )

    verify_safety(
        report,
        decision,
        "Committed decision",
    )

    listing = (
        await recovery_decision_storage_service
        .list_decisions(
            decision_status="STOP_RETRY",
            selected_action="STOP_RETRY",
        )
    )

    report.check(
        "Storage service listing",
        listing["pagination"]["total"] >= 1,
    )

    report.check(
        "Storage service pagination",
        listing["pagination"]["returned"]
        == len(listing["items"]),
    )

    print("\nPERSISTED RECOVERY DECISION")

    print(
        json.dumps(
            decision,
            indent=4,
            allow_nan=False,
        )
    )

    return decision


async def verify_cache(
    report,
    payment_id,
    decision,
):

    key = CacheKeys.recovery_decision(
        payment_id
    )

    report.check(
        "Environment-specific cache key",
        key.startswith("payment_recovery:")
        and key.endswith(
            f":recovery_decision:{payment_id}"
        ),
    )

    report.check(
        "Recovery cache TTL configuration",
        RECOVERY_DECISION_CACHE_TTL == 300,
    )

    report.check(
        "Recovery cache schema version",
        RECOVERY_DECISION_CACHE_VERSION
        == "1.0.0",
    )

    try:

        cached = (
            await recovery_decision_cache
            .get_decision(
                payment_id=payment_id
            )
        )

        report.check(
            "Cached decision matches PostgreSQL",
            cached == decision,
        )

        ttl = await recovery_decision_cache.get_ttl(
            payment_id=payment_id
        )

        report.check(
            "Redis expiration configured",
            ttl is not None
            and 0 < ttl <= 300,
        )

        print("Actual cache TTL:", ttl)

        result = (
            await recovery_decision_storage_service
            .get_decision(
                payment_id=payment_id
            )
        )

        report.check(
            "Validated cache hit",
            result["source"] == "redis"
            and result["decision"] == decision,
        )

        invalidated = (
            await recovery_decision_cache
            .invalidate_decision(
                payment_id=payment_id
            )
        )

        report.check(
            "Cache invalidation successful",
            invalidated is True,
        )

        report.check(
            "Invalidated cache returns none",
            await recovery_decision_cache.get_decision(
                payment_id=payment_id
            ) is None,
        )

        result = (
            await recovery_decision_storage_service
            .get_decision(
                payment_id=payment_id
            )
        )

        report.check(
            "Cache miss falls back to PostgreSQL",
            result["source"] == "database"
            and result["decision"] == decision,
        )

        report.check(
            "Cache automatically repopulated",
            await recovery_decision_cache.get_decision(
                payment_id=payment_id
            ) == decision,
        )

        valid_envelope = {
            "schema_version": (
                RECOVERY_DECISION_CACHE_VERSION
            ),
            "payment_id": payment_id,
            "decision": decision,
        }

        invalid_cases = [
            (
                "Invalid cache version rejected",
                {
                    **valid_envelope,
                    "schema_version": "0.0.0",
                },
            ),
            (
                "Cache envelope payment mismatch rejected",
                {
                    **valid_envelope,
                    "payment_id": "pay_invalid",
                },
            ),
            (
                "Invalid cached decision structure rejected",
                {
                    **valid_envelope,
                    "decision": [],
                },
            ),
            (
                "Unsafe cached execution rejected",
                {
                    **valid_envelope,
                    "decision": {
                        **decision,
                        "execution_authorized": True,
                    },
                },
            ),
            (
                "Unsafe cached retry rejected",
                {
                    **valid_envelope,
                    "decision": {
                        **decision,
                        "automatic_payment_retry_allowed": True,
                    },
                },
            ),
            (
                "Cached payment mismatch rejected",
                {
                    **valid_envelope,
                    "decision": {
                        **decision,
                        "payment_id": "pay_invalid",
                    },
                },
            ),
        ]

        for name, envelope in invalid_cases:

            report.require(
                f"{name}: test setup",
                await cache_service.set(
                    key,
                    envelope,
                    ttl=300,
                ),
            )

            report.check(
                name,
                await recovery_decision_cache.get_decision(
                    payment_id=payment_id
                ) is None,
            )

        stale = deepcopy(decision)

        stale["latency_ms"] += 1

        report.require(
            "Stale cache fixture stored",
            await recovery_decision_cache.set_decision(
                payment_id=payment_id,
                decision=stale,
            ),
        )

        result = (
            await recovery_decision_storage_service
            .get_decision(
                payment_id=payment_id
            )
        )

        report.check(
            "Stale cache rejected against PostgreSQL",
            result["source"] == "database"
            and result["decision"] == decision,
        )

        report.check(
            "Stale cache repaired",
            await recovery_decision_cache.get_decision(
                payment_id=payment_id
            ) == decision,
        )

        unsafe = deepcopy(decision)

        unsafe["learning_allowed"] = True

        await report.expect_async_error(
            "Unsafe cache write rejected",
            lambda: recovery_decision_cache.set_decision(
                payment_id=payment_id,
                decision=unsafe,
            ),
        )

        await report.expect_async_error(
            "Invalid cache identifier rejected",
            lambda: recovery_decision_cache.get_decision(
                payment_id="invalid"
            ),
        )

        # Simulate a cache read outage.

        from unittest.mock import AsyncMock, patch

        with patch.object(
            recovery_decision_cache,
            "get_decision",
            new=AsyncMock(
                return_value=None
            ),
        ), patch.object(
            recovery_decision_cache,
            "set_decision",
            new=AsyncMock(
                return_value=False
            ),
        ):

            result = (
                await recovery_decision_storage_service
                .get_decision(
                    payment_id=payment_id
                )
            )

            report.check(
                "Cache outage database fallback",
                result["source"] == "database"
                and result["decision"] == decision,
            )

            result = (
                await recovery_decision_storage_service
                .persist_decision(
                    payment_id=payment_id
                )
            )

            report.check(
                "Cache failure preserves committed decision",
                result["cache_stored"] is False
                and result["created"] is False
                and result["decision"] == decision,
            )

        unknown_payment = (
            "pay_" + uuid4().hex
        )

        await report.expect_async_error(
            "Unknown stored decision rejected",
            lambda: recovery_decision_storage_service
            .get_decision(
                payment_id=unknown_payment
            ),
            ResourceNotFoundError,
        )

    finally:

        restored = (
            await recovery_decision_cache.set_decision(
                payment_id=payment_id,
                decision=decision,
            )
        )

        report.check(
            "Original committed cache restored",
            restored is True,
        )

    report.check(
        "Final cache equals PostgreSQL",
        await recovery_decision_cache.get_decision(
            payment_id=payment_id
        ) == decision,
    )

    print("\nFINAL REDIS CACHE KEY")

    print(key)

    print(
        "Final TTL:",
        await recovery_decision_cache.get_ttl(
            payment_id=payment_id
        ),
    )


async def run_verification(
    report,
    payment_id,
    mode,
):

    try:

        if mode in {"repository", "all"}:

            await verify_repository(
                report,
                payment_id,
            )

        if mode in {"integration", "all"}:

            report.require(
                "Redis connection available",
                await check_redis_connection(),
            )

            decision = await verify_persistence(
                report,
                payment_id,
            )

            await verify_cache(
                report,
                payment_id,
                decision,
            )

        for module in (
            "app.ml.runtime",
            "app.recovery.runtime",
            "xgboost",
            "shap",
        ):

            report.check(
                f"Protected runtime not imported: {module}",
                module not in sys.modules,
            )

    finally:

        try:

            await close_redis_connection()

        finally:

            await close_database_connection()


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--mode",
        choices=[
            "repository",
            "integration",
            "all",
        ],
        default="repository",
    )

    parser.add_argument(
        "--payment-id",
        default=DEFAULT_PAYMENT_ID,
    )

    args = parser.parse_args()

    report = VerificationReport()

    try:

        asyncio.run(
            run_verification(
                report,
                args.payment_id,
                args.mode,
            )
        )

    except Exception as error:

        print(
            f"\nVerification error: "
            f"{type(error).__name__}: {error}"
        )

        report.check(
            "Verification execution",
            False,
        )

    return report.summary()


if __name__ == "__main__":

    sys.exit(main())