"""Verify protected outcome and feedback persistence."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import asyncio
import copy
import json

from uuid import uuid4
from unittest.mock import AsyncMock, patch

from sqlalchemy import select, func

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.cache.redis_client import close_redis_connection

from app.cache.cache_keys import CacheKeys

from app.cache.recovery_feedback_cache import (
    recovery_feedback_cache,
    validate_feedback_payload,
    RECOVERY_FEEDBACK_CACHE_TTL,
)

from app.db.models.payment import Payment
from app.db.models.recovery_execution import RecoveryExecution
from app.db.models.recovery_outcome import RecoveryOutcome
from app.db.models.recovery_feedback import RecoveryFeedback

from app.core.exceptions import (
    ResourceNotFoundError,
    ResourceConflictError,
)

# Import the recovery feedback storage service
from app.services.recovery_feedback_storage_service import (
    recovery_feedback_storage_service,
)

# Default payment ID
DEFAULT_PAYMENT_ID = verification_payment_id()

# Initialize the service reference
service = recovery_feedback_storage_service


class Verification:

    def __init__(self):

        self.passed = 0
        self.failed = 0
        self.skipped = 0

    def check(self, condition, description):

        if condition:

            self.passed += 1
            print(f"[PASSED] {description}")

        else:

            self.failed += 1
            print(f"[FAILED] {description}")

    def skip(self, description):

        self.skipped += 1
        print(f"[SKIPPED] {description}")

    def summary(self):

        total = (
            self.passed
            + self.failed
            + self.skipped
        )

        print("\n" + "=" * 70)
        print("RECOVERY FEEDBACK STORAGE VERIFICATION SUMMARY")
        print("=" * 70)

        print(f"Total checks: {total}")
        print(f"Passed: {self.passed}")
        print(f"Failed: {self.failed}")
        print(f"Skipped: {self.skipped}")

        print(
            "Final status:",
            "PASSED" if self.failed == 0 else "FAILED",
        )

        return 0 if self.failed == 0 else 1


class ControlledRollback(Exception):
    pass


async def get_execution_context(payment_id):

    async with AsyncSessionLocal() as session:

        statement = (
            select(
                RecoveryExecution.id,
                RecoveryExecution.decision_id,
                Payment.id,
            )
            .join(
                Payment,
                Payment.id == RecoveryExecution.payment_id,
            )
            .where(
                Payment.razorpay_payment_id == payment_id
            )
        )

        row = (
            await session.execute(statement)
        ).one_or_none()

        if row is None:
            raise RuntimeError(
                "Stored recovery execution is required."
            )

        return row


async def count_records(internal_payment_id):

    async with AsyncSessionLocal() as session:

        outcomes = await session.scalar(
            select(func.count(RecoveryOutcome.id))
            .where(
                RecoveryOutcome.payment_id
                == internal_payment_id
            )
        )

        feedback = await session.scalar(
            select(func.count(RecoveryFeedback.id))
            .join(
                RecoveryOutcome,
                RecoveryOutcome.id
                == RecoveryFeedback.outcome_id,
            )
            .where(
                RecoveryOutcome.payment_id
                == internal_payment_id
            )
        )

        return int(outcomes or 0), int(feedback or 0)


async def verify_storage(payment_id, verification):

    check = verification.check

    execution_id, decision_id, internal_payment_id = (
        await get_execution_context(payment_id)
    )

    arguments = {
        "payment_id": payment_id,
        "decision_id": decision_id,
        "execution_id": execution_id,
    }

    print("\nCONFIGURATION VERIFICATION")

    check(
        RECOVERY_FEEDBACK_CACHE_TTL == 300,
        "Feedback cache TTL is 300 seconds",
    )

    check(
        CacheKeys.recovery_feedback(payment_id).endswith(
            f":recovery_feedback:{payment_id}"
        ),
        "Feedback cache key is valid",
    )

    print("\nTRANSACTION VERIFICATION")

    before = await count_records(internal_payment_id)

    check(
        before in {(0, 0), (1, 1)},
        "Existing storage is consistent",
    )

    if before == (0, 0):

        try:

            async with AsyncSessionLocal() as session:

                async with session.begin():

                    temporary = await service.persist_in_transaction(
                        session,
                        **arguments,
                    )

                    check(
                        temporary["created"] is True,
                        "Temporary outcome and feedback created",
                    )

                    cached = await service.cache_committed_feedback(
                        payment_id=payment_id,
                        feedback=temporary["data"],
                    )

                    check(
                        cached is False,
                        "Uncommitted records cannot be cached",
                    )

                    raise ControlledRollback()

        except ControlledRollback:

            pass

        check(
            await count_records(internal_payment_id) == (0, 0),
            "Both records rolled back successfully",
        )

    else:

        verification.skip(
            "First-insertion rollback requires an unused execution"
        )

    print("\nPERSISTENCE VERIFICATION")

    first = await service.persist_feedback(
        **arguments
    )

    check(
        first["created"] == (before == (0, 0)),
        "Creation status is correct",
    )

    check(
        first["source"] == "database",
        "PostgreSQL is authoritative",
    )

    check(
        await count_records(internal_payment_id) == (1, 1),
        "Exactly one outcome and one feedback record",
    )

    payload = first["data"]

    outcome = payload["outcome"]
    observation = payload["observation"]
    feedback = payload["feedback"]

    check(
        outcome["payment_id"] == payment_id,
        "Outcome payment identity preserved",
    )

    check(
        outcome["execution_id"] == str(execution_id),
        "Outcome execution identity preserved",
    )

    check(
        outcome["decision_id"] == str(decision_id),
        "Outcome decision identity preserved",
    )

    check(
        feedback["outcome_id"] == outcome["outcome_id"],
        "Feedback references the correct outcome",
    )

    check(
        observation["payment_id"] == payment_id,
        "Observation payment identity preserved",
    )

    check(
        outcome["outstanding_amount_paise"]
        == observation["order_amount_due_paise"],
        "Observed outstanding balance preserved",
    )

    check(
        outcome["outcome_status"] in {"BLOCKED", "STOPPED"},
        "Protected outcome classification",
    )

    print("\nSAFETY VERIFICATION")

    expected_flags = {
        "simulation_only": True,
        "outcome_verified": False,
        "attribution_verified": False,
        "execution_authorized": False,
        "execution_performed": False,
        "learning_allowed": False,
        "feedback_expected": False,
        "posterior_updated": False,
        "deployment_status": "NOT_APPROVED",
        "learning_mode": "DISABLED",
        "feedback_status": "NOT_ELIGIBLE",
        "recovered_amount_paise": 0,
        "reward": None,
    }

    for name, record in (
        ("Outcome", outcome),
        ("Feedback", feedback),
    ):

        for field, expected in expected_flags.items():

            actual = record.get(field)

            check(
                field in record
                and type(actual) is type(expected)
                and actual == expected,
                f"{name}: {field}",
            )

    check(
        feedback["reward_assigned"] is False,
        "No reward assigned",
    )

    check(
        feedback["reward_eligible"] is False,
        "Feedback is not reward eligible",
    )

    check(
        feedback["alpha_increment"] == 0,
        "Alpha increment remains zero",
    )

    check(
        feedback["beta_increment"] == 0,
        "Beta increment remains zero",
    )

    print("\nDUPLICATE PREVENTION VERIFICATION")

    repeated = await service.persist_feedback(
        **arguments
    )

    check(
        repeated["created"] is False,
        "Repeated persistence does not create records",
    )

    check(
        repeated["data"] == payload,
        "Original identifiers and timestamps preserved",
    )

    concurrent = await asyncio.gather(
        service.persist_feedback(**arguments),
        service.persist_feedback(**arguments),
    )

    check(
        all(
            result["created"] is False
            for result in concurrent
        ),
        "Concurrent repeated requests are idempotent",
    )

    check(
        all(
            result["data"] == payload
            for result in concurrent
        ),
        "Concurrent requests return identical records",
    )

    check(
        await count_records(internal_payment_id) == (1, 1),
        "Duplicate requests preserve database counts",
    )

    print("\nCACHE VERIFICATION")

    check(
        repeated["cache_stored"] is True,
        "Committed feedback stored in Redis",
    )

    cached = await recovery_feedback_cache.get_feedback(
        payment_id=payment_id,
    )

    check(
        cached == payload,
        "Redis matches committed PostgreSQL data",
    )

    ttl = await recovery_feedback_cache.get_ttl(
        payment_id=payment_id,
    )

    check(
        ttl is not None and 0 < ttl <= 300,
        "Redis expiration is valid",
    )

    retrieved = await service.get_feedback(
        payment_id=payment_id,
    )

    check(
        retrieved["source"] == "redis",
        "Matching cached feedback returned",
    )

    check(
        retrieved["data"] == payload,
        "Retrieved feedback is unchanged",
    )

    await recovery_feedback_cache.invalidate_feedback(
        payment_id=payment_id,
    )

    check(
        await recovery_feedback_cache.get_feedback(
            payment_id=payment_id
        ) is None,
        "Feedback cache invalidation",
    )

    fallback = await service.get_feedback(
        payment_id=payment_id,
    )

    check(
        fallback["source"] == "database",
        "Cache miss falls back to PostgreSQL",
    )

    check(
        fallback["data"] == payload,
        "Database fallback preserves feedback",
    )

    with patch.object(
        recovery_feedback_cache,
        "get_feedback",
        new=AsyncMock(
            side_effect=ConnectionError(
                "Controlled Redis read failure"
            )
        ),
    ), patch.object(
        recovery_feedback_cache,
        "set_feedback",
        new=AsyncMock(
            side_effect=ConnectionError(
                "Controlled Redis write failure"
            )
        ),
    ):

        unavailable = await service.get_feedback(
            payment_id=payment_id,
        )

        check(
            unavailable["source"] == "database",
            "Redis outage uses database fallback",
        )

        check(
            unavailable["data"] == payload,
            "Redis outage does not change stored feedback",
        )

        persisted = await service.persist_feedback(
            **arguments
        )

        check(
            persisted["cache_stored"] is False,
            "Redis failure does not invalidate persistence",
        )

        check(
            persisted["data"] == payload,
            "Persistence survives Redis failure",
        )

    print("\nUNSAFE PAYLOAD VERIFICATION")

    invalid_fields = (
        ("outcome", "reward", 1),
        ("outcome", "reward", 0),
        ("outcome", "learning_allowed", True),
        ("outcome", "execution_authorized", True),
        ("outcome", "outcome_verified", True),
        ("outcome", "posterior_updated", True),
        ("outcome", "outcome_status", "SUCCESS"),
        ("outcome", "outcome_status", "FAILED"),
        ("outcome", "deployment_status", "APPROVED"),
        ("feedback", "reward_assigned", True),
        ("feedback", "reward_eligible", True),
        ("feedback", "alpha_increment", 1),
        ("feedback", "beta_increment", 1),
        ("feedback", "posterior_updated", True),
        ("feedback", "outcome_id", str(uuid4())),
        ("feedback", "execution_id", str(uuid4())),
        ("feedback", "reward_id", str(uuid4())),
        ("observation", "payment_id", "pay_invalid"),
    )

    for section, field, value in invalid_fields:

        invalid = copy.deepcopy(payload)

        invalid[section][field] = value

        rejected = False

        try:

            validate_feedback_payload(
                payment_id=payment_id,
                payload=invalid,
            )

        except (ValueError, ResourceConflictError):

            rejected = True

        check(
            rejected,
            f"Unsafe payload rejected: {section}.{field}",
        )

    print("\nIDENTITY VERIFICATION")

    invalid_arguments = (
        {
            **arguments,
            "decision_id": uuid4(),
        },
        {
            **arguments,
            "execution_id": uuid4(),
        },
    )

    for invalid in invalid_arguments:

        rejected = False

        try:

            await service.persist_feedback(
                **invalid
            )

        except (
            ResourceNotFoundError,
            ResourceConflictError,
        ):

            rejected = True

        check(
            rejected,
            "Mismatched recovery identity rejected",
        )

    check(
        await count_records(internal_payment_id) == (1, 1),
        "Final database counts remain unchanged",
    )

    final = await service.get_feedback(
        payment_id=payment_id,
    )

    check(
        final["data"] == payload,
        "Final persisted feedback remains unchanged",
    )

    print("\nPERSISTED FEEDBACK DETAILS")

    print(
        json.dumps(
            {
                "payment_id": payment_id,
                "execution_id": str(execution_id),
                "decision_id": str(decision_id),
                "outcome_id": outcome["outcome_id"],
                "feedback_id": feedback["reward_id"],
                "outcome_status": outcome["outcome_status"],
                "feedback_status": feedback["feedback_status"],
                "reward": feedback["reward"],
                "alpha_increment": feedback["alpha_increment"],
                "beta_increment": feedback["beta_increment"],
                "learning_allowed": feedback["learning_allowed"],
                "deployment_status": feedback["deployment_status"],
            },
            indent=4,
        )
    )


async def main(payment_id):

    verification = Verification()

    try:

        await verify_storage(
            payment_id,
            verification,
        )

    except Exception as exc:

        verification.check(
            False,
            f"Unexpected verification error: {exc}",
        )

    finally:

        await close_redis_connection()
        await close_database_connection()

    return verification.summary()


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--payment-id",
        default=DEFAULT_PAYMENT_ID,
    )

    args = parser.parse_args()

    raise SystemExit(
        asyncio.run(
            main(args.payment_id)
        )
    )