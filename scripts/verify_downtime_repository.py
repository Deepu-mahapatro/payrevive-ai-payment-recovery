"""Verify downtime persistence and status transitions."""

import asyncio
from datetime import datetime, timezone, timedelta
from uuid import uuid4

from app.core.config import get_api_settings
from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)
from app.repositories.downtime_repository import DowntimeRepository


async def main():

    if get_api_settings().app_environment not in {
        "development", "testing"
    }:
        raise RuntimeError("Verification requires a test environment.")

    results = []

    def check(name, condition):
        results.append(bool(condition))
        status = "PASSED" if condition else "FAILED"
        print(f"[{status}] {name}")

    print("=" * 55)
    print("DOWNTIME REPOSITORY VERIFICATION")
    print("=" * 55)

    downtime_id = f"down_TEST{uuid4().hex}"

    now = datetime.now(timezone.utc)

    data = {
        "razorpay_downtime_id": downtime_id,
        "method": "netbanking",
        "status": "started",
        "severity": "high",
        "scheduled": False,
        "instrument": {"bank": "HDFC"},
        "instrument_schema": ["bank"],
        "started_at": now - timedelta(minutes=5),
        "ended_at": None,
        "razorpay_created_at": now - timedelta(minutes=5),
        "razorpay_updated_at": now - timedelta(minutes=5),
    }

    try:
        async with AsyncSessionLocal() as session:

            repository = DowntimeRepository(session)

            initial_count = await repository.count()

            check(
                "Unknown downtime returns None",
                await repository.get_by_razorpay_id(
                    downtime_id
                ) is None,
            )

            record = await repository.upsert(**data)

            internal_id = record.id

            check(
                "Downtime record created",
                internal_id is not None,
            )

            check(
                "Downtime ID stored",
                record.razorpay_downtime_id == downtime_id,
            )

            check("Initial status stored", record.status == "started")
            check("Payment method stored", record.method == "netbanking")
            check("Severity stored", record.severity == "high")
            check("Instrument stored", record.instrument == {"bank": "HDFC"})

            fetched = await repository.get_by_razorpay_id(
                downtime_id
            )

            check(
                "Downtime retrieval",
                fetched is not None and fetched.id == internal_id,
            )

            duplicate = await repository.upsert(**data)

            check(
                "Duplicate preserves internal ID",
                duplicate.id == internal_id,
            )

            check(
                "Duplicate prevents additional rows",
                await repository.count() == initial_count + 1,
            )

            active = await repository.list_active()

            check(
                "Active downtime listed",
                any(item.id == internal_id for item in active),
            )

            active = await repository.list_active(
                method="netbanking"
            )

            check(
                "Payment method filtering",
                any(item.id == internal_id for item in active),
            )

            updated_data = {
                **data,
                "status": "updated",
                "severity": "medium",
                "razorpay_updated_at": now - timedelta(minutes=2),
            }

            updated = await repository.upsert(**updated_data)

            check(
                "Downtime status updated",
                updated.status == "updated",
            )

            check(
                "Downtime severity updated",
                updated.severity == "medium",
            )

            stale = await repository.upsert(**data)

            check(
                "Stale event cannot overwrite newer state",
                stale.status == "updated",
            )

            resolved_data = {
                **updated_data,
                "status": "resolved",
                "ended_at": now,
                "razorpay_updated_at": now,
            }

            resolved = await repository.upsert(**resolved_data)

            check(
                "Downtime resolved",
                resolved.status == "resolved",
            )

            check(
                "Resolution timestamp stored",
                resolved.ended_at == now,
            )

            active = await repository.list_active()

            check(
                "Resolved downtime excluded from active list",
                not any(item.id == internal_id for item in active),
            )

            reopened = await repository.upsert(
                **{
                    **updated_data,
                    "razorpay_updated_at": now + timedelta(seconds=1),
                }
            )

            check(
                "Resolved downtime cannot reopen",
                reopened.status == "resolved",
            )

            try:
                await repository.upsert(
                    **{**data, "status": "invalid"}
                )
                check("Invalid status rejected", False)

            except ValueError:
                check("Invalid status rejected", True)

            try:
                await repository.upsert(
                    **{
                        **data,
                        "ended_at": now - timedelta(minutes=10),
                    }
                )
                check("Invalid downtime period rejected", False)

            except ValueError:
                check("Invalid downtime period rejected", True)

            # Remove all test changes without committing.
            await session.rollback()

        async with AsyncSessionLocal() as session:

            repository = DowntimeRepository(session)

            check(
                "Test data rollback successful",
                await repository.get_by_razorpay_id(
                    downtime_id
                ) is None,
            )

    except Exception as exc:
        check(
            f"Unexpected error: {type(exc).__name__}",
            False,
        )
        raise

    finally:
        await close_database_connection()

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