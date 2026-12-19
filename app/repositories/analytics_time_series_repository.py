"""Read aggregated payment time-series data from PostgreSQL."""

from sqlalchemy import func, select, text

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.payment import Payment

from app.schemas.analytics import AnalyticsRequest


class AnalyticsTimeSeriesRepository:

    def __init__(self, session: AsyncSession):

        self.session = session

    async def collect(
        self,
        request: AnalyticsRequest,
    ) -> list[dict]:

        if self.session.in_transaction():

            raise RuntimeError(
                "Analytics requires a fresh database session."
            )

        successful = (
            (Payment.status == "captured")
            & Payment.captured.is_(True)
        )

        failed = Payment.status == "failed"

        bucket = func.date_trunc(
            request.interval,
            Payment.razorpay_created_at,
            "UTC",
        ).label("bucket_start")

        statement = (

            select(

                bucket,

                func.count(Payment.id).label(
                    "total_payments"
                ),

                func.count(Payment.id)
                .filter(successful)
                .label("successful_payments"),

                func.count(Payment.id)
                .filter(failed)
                .label("failed_payments"),

                func.coalesce(
                    func.sum(Payment.amount)
                    .filter(successful),
                    0,
                ).label(
                    "successful_payment_value_paise"
                ),

                func.coalesce(
                    func.sum(Payment.amount)
                    .filter(failed),
                    0,
                ).label(
                    "failed_payment_value_paise"
                ),
            )

            .where(

                Payment.currency == request.currency,

                Payment.razorpay_created_at
                >= request.date_range.start,

                Payment.razorpay_created_at
                < request.date_range.end,
            )

            .group_by(bucket)

            .order_by(bucket)
        )

        async with self.session.begin():

            await self.session.execute(

                text(
                    "SET TRANSACTION ISOLATION LEVEL "
                    "REPEATABLE READ, READ ONLY"
                )
            )

            result = await self.session.execute(
                statement
            )

            rows = [
                dict(row)
                for row in result.mappings()
            ]

        return rows