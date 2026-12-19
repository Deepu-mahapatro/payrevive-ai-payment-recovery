"""Read payment analytics directly from PostgreSQL."""

from sqlalchemy import (
    select,
    func,
    and_,
    text,
)

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.payment import Payment
from app.db.models.order import Order
from app.db.models.prediction import Prediction

from app.schemas.analytics import AnalyticsRequest


class PaymentAnalyticsRepository:

    def __init__(self, session: AsyncSession):

        self.session = session

    @staticmethod
    def payment_filters(request: AnalyticsRequest):

        return (
            Payment.currency == request.currency,

            Payment.razorpay_created_at
            >= request.date_range.start,

            Payment.razorpay_created_at
            < request.date_range.end,
        )

    @staticmethod
    def order_filters(request: AnalyticsRequest):

        return (
            Order.currency == request.currency,

            Order.razorpay_created_at
            >= request.date_range.start,

            Order.razorpay_created_at
            < request.date_range.end,
        )

    @staticmethod
    def successful_condition():

        return and_(
            Payment.status == "captured",
            Payment.captured.is_(True),
        )

    @staticmethod
    def failed_condition():

        return Payment.status == "failed"

    @staticmethod
    def normalize_category(column):

        return func.coalesce(
            func.nullif(func.btrim(column), ""),
            "UNKNOWN",
        )

    async def get_payment_totals(
        self,
        request: AnalyticsRequest,
    ) -> dict:

        successful = self.successful_condition()

        failed = self.failed_condition()

        statement = select(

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

        ).where(
            *self.payment_filters(request)
        )

        result = await self.session.execute(
            statement
        )

        return {
            key: int(value)
            for key, value
            in result.mappings().one().items()
        }

    async def get_order_totals(
        self,
        request: AnalyticsRequest,
    ) -> dict:

        statement = select(

            func.count(Order.id).label(
                "total_orders"
            ),

            func.count(Order.id)
            .filter(Order.amount_due == 0)
            .label("paid_orders"),

            func.count(Order.id)
            .filter(Order.amount_due > 0)
            .label("outstanding_orders"),

            func.coalesce(
                func.sum(Order.amount),
                0,
            ).label("total_order_value_paise"),

            func.coalesce(
                func.sum(Order.amount_paid),
                0,
            ).label("paid_amount_paise"),

            func.coalesce(
                func.sum(Order.amount_due),
                0,
            ).label("outstanding_amount_paise"),

        ).where(
            *self.order_filters(request)
        )

        result = await self.session.execute(
            statement
        )

        return {
            key: int(value)
            for key, value
            in result.mappings().one().items()
        }

    async def get_diagnosed_failures(
        self,
        request: AnalyticsRequest,
    ) -> int:

        statement = (
            select(
                func.count(
                    func.distinct(Payment.id)
                )
            )
            .select_from(Payment)
            .join(
                Prediction,
                Prediction.payment_id == Payment.id,
            )
            .where(
                *self.payment_filters(request),
                self.failed_condition(),
            )
        )

        result = await self.session.execute(
            statement
        )

        return int(result.scalar_one())

    async def get_payment_distribution(
        self,
        request: AnalyticsRequest,
        *,
        field: str,
        failed_only: bool = False,
    ) -> dict[str, int]:

        allowed_fields = {
            "status": Payment.status,
            "method": Payment.method,
            "error_reason": Payment.error_reason,
            "error_code": Payment.error_code,
        }

        if field not in allowed_fields:
            raise ValueError(
                "Unsupported distribution field."
            )

        category = self.normalize_category(
            allowed_fields[field]
        )

        statement = (
            select(
                category.label("category"),
                func.count(Payment.id).label("count"),
            )
            .where(
                *self.payment_filters(request)
            )
            .group_by(category)
        )

        if failed_only:

            statement = statement.where(
                self.failed_condition()
            )

        result = await self.session.execute(
            statement
        )

        return {
            row.category: int(row.count)
            for row in result
        }

    async def get_diagnosis_distribution(
        self,
        request: AnalyticsRequest,
    ) -> dict[str, int]:

        category = Prediction.diagnosis_status

        statement = (
            select(
                category.label("category"),

                func.count(
                    func.distinct(Payment.id)
                ).label("count"),
            )
            .select_from(Payment)
            .join(
                Prediction,
                Prediction.payment_id == Payment.id,
            )
            .where(
                *self.payment_filters(request),
                self.failed_condition(),
            )
            .group_by(category)
        )

        result = await self.session.execute(
            statement
        )

        return {
            row.category: int(row.count)
            for row in result
        }

    async def collect(
        self,
        request: AnalyticsRequest,
    ) -> dict:

        if self.session.in_transaction():

            raise RuntimeError(
                "Analytics requires a fresh database session."
            )

        async with self.session.begin():

            await self.session.execute(
                text(
                    "SET TRANSACTION ISOLATION LEVEL "
                    "REPEATABLE READ, READ ONLY"
                )
            )

            return {

                "payments": (
                    await self.get_payment_totals(request)
                ),

                "orders": (
                    await self.get_order_totals(request)
                ),

                "diagnosed_failures": (
                    await self.get_diagnosed_failures(
                        request
                    )
                ),

                "payment_status": (
                    await self.get_payment_distribution(
                        request,
                        field="status",
                    )
                ),

                "payment_method": (
                    await self.get_payment_distribution(
                        request,
                        field="method",
                    )
                ),

                "failure_reason": (
                    await self.get_payment_distribution(
                        request,
                        field="error_reason",
                        failed_only=True,
                    )
                ),

                "failure_code": (
                    await self.get_payment_distribution(
                        request,
                        field="error_code",
                        failed_only=True,
                    )
                ),

                "diagnosis_status": (
                    await self.get_diagnosis_distribution(
                        request
                    )
                ),
            }