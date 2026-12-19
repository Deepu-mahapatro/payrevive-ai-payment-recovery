"""Manage payment gateway downtime database operations."""

from datetime import datetime

from sqlalchemy import and_, or_, select, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.payment_downtime import PaymentDowntime


class DowntimeRepository:

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_razorpay_id(
        self,
        downtime_id: str,
    ) -> PaymentDowntime | None:

        statement = select(PaymentDowntime).where(
            PaymentDowntime.razorpay_downtime_id == downtime_id
        )

        result = await self.session.execute(statement)

        return result.scalar_one_or_none()

    async def upsert(
        self,
        *,
        razorpay_downtime_id: str,
        method: str,
        status: str,
        severity: str,
        scheduled: bool,
        instrument: dict,
        instrument_schema: list,
        started_at: datetime,
        ended_at: datetime | None,
        razorpay_created_at: datetime,
        razorpay_updated_at: datetime,
    ) -> PaymentDowntime:

        if status not in {"started", "updated", "resolved"}:
            raise ValueError("Invalid downtime status.")

        if ended_at is not None and ended_at < started_at:
            raise ValueError("Invalid downtime period.")

        if status == "resolved" and ended_at is None:
            raise ValueError("Resolved downtime requires an end time.")

        statement = insert(PaymentDowntime).values(
            razorpay_downtime_id=razorpay_downtime_id,
            method=method,
            status=status,
            severity=severity,
            scheduled=scheduled,
            instrument=instrument,
            instrument_schema=instrument_schema,
            started_at=started_at,
            ended_at=ended_at,
            razorpay_created_at=razorpay_created_at,
            razorpay_updated_at=razorpay_updated_at,
        )

        incoming = statement.excluded

        statement = statement.on_conflict_do_update(
            index_elements=["razorpay_downtime_id"],
            set_={
                "method": incoming.method,
                "status": incoming.status,
                "severity": incoming.severity,
                "scheduled": incoming.scheduled,
                "instrument": incoming.instrument,
                "instrument_schema": incoming.instrument_schema,
                "started_at": incoming.started_at,
                "ended_at": incoming.ended_at,
                "razorpay_updated_at": incoming.razorpay_updated_at,
                "updated_at": func.now(),
            },
            where=and_(
                # Do not reopen a resolved downtime.
                or_(
                    PaymentDowntime.status != "resolved",
                    incoming.status == "resolved",
                ),
                # Reject older updates and prioritize resolution.
                or_(
                    incoming.razorpay_updated_at
                    > PaymentDowntime.razorpay_updated_at,
                    and_(
                        incoming.razorpay_updated_at
                        == PaymentDowntime.razorpay_updated_at,
                        or_(
                            incoming.status == "resolved",
                            and_(
                                incoming.status == "updated",
                                PaymentDowntime.status == "started",
                            ),
                        ),
                    ),
                ),
            ),
        ).returning(PaymentDowntime)

        result = await self.session.execute(
            statement,
            execution_options={"populate_existing": True},
        )

        downtime = result.scalar_one_or_none()

        if downtime is not None:
            return downtime

        # Preserve the latest stored state for stale events.
        existing = await self.get_by_razorpay_id(
            razorpay_downtime_id
        )

        if existing is None:
            raise RuntimeError("Downtime persistence failed.")

        await self.session.refresh(existing)

        return existing

    async def list_active(
        self,
        method: str | None = None,
    ) -> list[PaymentDowntime]:

        statement = select(PaymentDowntime).where(
            PaymentDowntime.status.in_(["started", "updated"]),
            PaymentDowntime.started_at <= func.now(),
        )

        if method is not None:
            statement = statement.where(
                PaymentDowntime.method == method
            )

        statement = statement.order_by(
            PaymentDowntime.started_at.desc()
        )

        result = await self.session.execute(statement)

        return list(result.scalars().all())

    async def count(
        self,
        status: str | None = None,
    ) -> int:

        statement = select(
            func.count(PaymentDowntime.id)
        )

        if status is not None:
            statement = statement.where(
                PaymentDowntime.status == status
            )

        result = await self.session.execute(statement)

        return result.scalar_one()