"""Retrieve payment gateway downtime state."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.cache.downtime_cache import downtime_cache
from app.db.models import PaymentDowntime
from app.repositories.downtime_repository import DowntimeRepository


def serialize_downtime(
    record: PaymentDowntime,
) -> dict[str, Any]:
    """Convert a downtime database record into JSON data."""

    return {
        "razorpay_downtime_id": record.razorpay_downtime_id,
        "method": record.method,
        "status": record.status,
        "severity": record.severity,
        "scheduled": record.scheduled,
        "instrument": record.instrument,
        "instrument_schema": record.instrument_schema,

        "started_at": record.started_at.isoformat(),

        "ended_at": (
            record.ended_at.isoformat()
            if record.ended_at is not None
            else None
        ),

        "razorpay_created_at": (
            record.razorpay_created_at.isoformat()
        ),

        "razorpay_updated_at": (
            record.razorpay_updated_at.isoformat()
        ),
    }


class DowntimeStateService:
    """Provide cached and authoritative downtime information."""

    async def get_downtime(
        self,
        session: AsyncSession,
        downtime_id: str,
        *,
        use_cache: bool = True,
    ) -> dict[str, Any] | None:

        # Read Redis for non-critical lookups.
        if use_cache:

            cached = await downtime_cache.get(
                downtime_id
            )

            if cached is not None:
                return cached

        # Retrieve the authoritative database record.
        repository = DowntimeRepository(session)

        record = await repository.get_by_razorpay_id(
            downtime_id
        )

        if record is None:
            return None

        data = serialize_downtime(record)

        # Populate Redis for subsequent lookups.
        if use_cache:

            await downtime_cache.set(
                downtime_id,
                data,
            )

        return data

    async def get_active_downtimes(
        self,
        session: AsyncSession,
        method: str | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve authoritative active downtime records."""

        repository = DowntimeRepository(session)

        records = await repository.list_active(
            method=method
        )

        return [
            serialize_downtime(record)
            for record in records
        ]

    async def is_method_affected(
        self,
        session: AsyncSession,
        method: str,
        instrument: dict[str, str] | None = None,
    ) -> bool:
        """Check whether a payment method may be affected."""

        records = await self.get_active_downtimes(
            session,
            method=method,
        )

        for record in records:

            affected_instrument = record["instrument"]

            # Empty instrument means method-wide downtime.
            if not affected_instrument:
                return True

            # Missing payment instrument information.
            if not instrument:
                return True

            # Check for conflicting instrument attributes.
            conflict = any(
                key in instrument
                and instrument[key] != value
                for key, value in affected_instrument.items()
            )

            if not conflict:
                return True

        return False

    async def invalidate_downtime(
        self,
        downtime_id: str,
    ) -> bool:
        """Invalidate outdated Redis downtime information."""

        return await downtime_cache.invalidate(
            downtime_id
        )


downtime_state_service = DowntimeStateService()