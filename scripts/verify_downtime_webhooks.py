"""Verify downtime webhook mapping and durable processing."""

import asyncio
import json
import time

from uuid import uuid4

from sqlalchemy import delete, select

from app.core.config import get_api_settings
from app.core.exceptions import InvalidWebhookPayloadError

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.db.models import (
    PaymentDowntime,
    WebhookEvent,
)

from app.repositories.downtime_repository import (
    DowntimeRepository,
)

from app.services.webhook_mapper import (
    SUPPORTED_EVENTS,
    parse_webhook_event,
    map_webhook_event,
)

from app.services.webhook_processor import (
    process_persisted_webhook,
)


async def main():

    settings = get_api_settings()

    if settings.app_environment not in {
        "development",
        "testing",
    }:

        raise RuntimeError(
            "Verification requires a test environment."
        )

    if not settings.razorpay_account_id:

        raise RuntimeError(
            "Razorpay account ID is not configured."
        )

    results = []

    def check(name, condition):

        results.append(bool(condition))

        status = "PASSED" if condition else "FAILED"

        print(f"[{status}] {name}")

    print("=" * 55)
    print("DOWNTIME WEBHOOK VERIFICATION")
    print("=" * 55)

    test_id = uuid4().hex

    downtime_id = f"down_TEST{test_id}"

    event_ids = []

    now = int(time.time())

    begin = now - 300

    def build_payload(status, **changes):

        entity = {
            "id": downtime_id,
            "entity": "payment.downtime",
            "method": "netbanking",
            "begin": begin,
            "end": now if status == "resolved" else None,
            "status": status,
            "scheduled": False,
            "severity": "high",
            "instrument": {
                "bank": "HDFC",
            },
            "instrument_schema": ["bank"],
            "created_at": begin,
            "updated_at": now,
        }

        entity.update(changes)

        return {
            "entity": "event",
            "account_id": settings.razorpay_account_id,
            "event": f"payment.downtime.{status}",
            "contains": ["payment.downtime"],
            "payload": {
                "payment.downtime": {
                    "entity": entity,
                }
            },
            "created_at": now,
        }

    def prepare_event(payload):

        event_id = f"evt_test_{uuid4().hex}"

        event_ids.append(event_id)

        raw_body = json.dumps(payload).encode("utf-8")

        event = parse_webhook_event(raw_body)

        return map_webhook_event(
            event,
            event_id,
            raw_body,
        )

    async def process(event_data):

        async with AsyncSessionLocal() as session:

            return await process_persisted_webhook(
                session,
                event_data,
            )

    async def get_downtime():

        async with AsyncSessionLocal() as session:

            repository = DowntimeRepository(session)

            return await repository.get_by_razorpay_id(
                downtime_id
            )

    try:

        check(
            "All seven webhook events registered",
            SUPPORTED_EVENTS == {
                "payment.failed",
                "payment.authorized",
                "payment.captured",
                "order.paid",
                "payment.downtime.started",
                "payment.downtime.updated",
                "payment.downtime.resolved",
            },
        )

        started_data = prepare_event(
            build_payload(
                "started",
                updated_at=begin,
                notes={"ignored": "test"},
            )
        )

        entity = started_data["payload"]["payload"][
            "payment.downtime"
        ]["entity"]

        check(
            "Downtime entity mapped",
            entity["id"] == downtime_id,
        )

        check(
            "Unknown fields removed",
            "notes" not in entity,
        )

        check(
            "No payment or order association",
            started_data["razorpay_order_id"] is None
            and started_data["razorpay_payment_id"] is None,
        )

        started = await process(started_data)

        check(
            "Started event processed",
            started.received and not started.duplicate,
        )

        record = await get_downtime()

        check(
            "Downtime persisted",
            record is not None,
        )

        check(
            "Started status stored",
            record is not None
            and record.status == "started",
        )

        check(
            "Instrument stored",
            record is not None
            and record.instrument == {"bank": "HDFC"},
        )

        duplicate = await process(started_data)

        check(
            "Duplicate event ignored",
            duplicate.received and duplicate.duplicate,
        )

        updated_data = prepare_event(
            build_payload(
                "updated",
                severity="medium",
                updated_at=now - 60,
            )
        )

        updated = await process(updated_data)

        check(
            "Updated event processed",
            updated.received and not updated.duplicate,
        )

        record = await get_downtime()

        check(
            "Updated status stored",
            record.status == "updated",
        )

        check(
            "Updated severity stored",
            record.severity == "medium",
        )

        stale_data = prepare_event(
            build_payload(
                "started",
                updated_at=begin,
            )
        )

        await process(stale_data)

        record = await get_downtime()

        check(
            "Stale event cannot overwrite state",
            record.status == "updated",
        )

        resolved_data = prepare_event(
            build_payload("resolved")
        )

        resolved = await process(resolved_data)

        check(
            "Resolved event processed",
            resolved.received and not resolved.duplicate,
        )

        record = await get_downtime()

        check(
            "Resolved status stored",
            record.status == "resolved",
        )

        check(
            "Resolution timestamp stored",
            record.ended_at is not None
            and int(record.ended_at.timestamp()) == now,
        )

        reopened_data = prepare_event(
            build_payload(
                "updated",
                updated_at=now + 1,
            )
        )

        await process(reopened_data)

        record = await get_downtime()

        check(
            "Resolved downtime cannot reopen",
            record.status == "resolved",
        )

        invalid_cases = [
            (
                "Invalid downtime ID rejected",
                build_payload("started", id="invalid"),
            ),
            (
                "Missing resolution time rejected",
                build_payload("resolved", end=None),
            ),
            (
                "Invalid downtime period rejected",
                build_payload("resolved", end=begin - 1),
            ),
            (
                "Event status mismatch rejected",
                build_payload("started", status="updated"),
            ),
            (
                "Invalid instrument schema rejected",
                build_payload(
                    "started",
                    instrument_schema=["network"],
                ),
            ),
        ]

        for name, payload in invalid_cases:

            try:

                prepare_event(payload)

                check(name, False)

            except InvalidWebhookPayloadError:

                check(name, True)

        async with AsyncSessionLocal() as session:

            statement = select(WebhookEvent).where(
                WebhookEvent.event_id.in_(event_ids)
            )

            result = await session.execute(statement)

            events = list(result.scalars().all())

            check(
                "Five unique valid webhook records stored",
                len(events) == 5,
            )

            check(
                "All valid events marked processed",
                len(events) == 5
                and all(
                    item.processing_status == "processed"
                    for item in events
                ),
            )

            repository = DowntimeRepository(session)

            active = await repository.list_active()

            check(
                "Resolved downtime excluded from active state",
                not any(
                    item.razorpay_downtime_id == downtime_id
                    for item in active
                ),
            )

    except Exception as exc:

        check(
            f"Unexpected error: {type(exc).__name__}",
            False,
        )

        raise

    finally:

        try:

            async with AsyncSessionLocal() as session:

                async with session.begin():

                    await session.execute(
                        delete(WebhookEvent).where(
                            WebhookEvent.event_id.in_(event_ids)
                        )
                    )

                    await session.execute(
                        delete(PaymentDowntime).where(
                            PaymentDowntime.razorpay_downtime_id
                            == downtime_id
                        )
                    )

            async with AsyncSessionLocal() as session:

                repository = DowntimeRepository(session)

                record = await repository.get_by_razorpay_id(
                    downtime_id
                )

                remaining = await session.execute(
                    select(WebhookEvent).where(
                        WebhookEvent.event_id.in_(event_ids)
                    )
                )

                check(
                    "Test data cleanup",
                    record is None
                    and not remaining.scalars().all(),
                )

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