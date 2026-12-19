"""Build complete payment time-series analytics."""

from datetime import datetime, timedelta, timezone

from app.db.session import AsyncSessionLocal

from app.schemas.analytics import AnalyticsRequest

from app.schemas.analytics_report import (
    PaymentTimeSeriesPoint,
    PaymentTimeSeriesResponse,
)

from app.repositories.analytics_time_series_repository import (
    AnalyticsTimeSeriesRepository,
)

from app.services.analytics_aggregation_service import (
    analytics_aggregation_service,
)

from app.services.analytics_calculation_service import (
    analytics_calculation_service,
)


class AnalyticsTimeSeriesService:

    def __init__(self):

        self.aggregation = analytics_aggregation_service

        self.calculator = analytics_calculation_service

    @staticmethod
    def floor_bucket(
        value: datetime,
        interval: str,
    ) -> datetime:

        if (
            value.tzinfo is None
            or value.utcoffset() is None
        ):

            raise ValueError(
                "Timezone-aware timestamp required."
            )

        value = value.astimezone(timezone.utc)

        midnight = value.replace(
            hour=0,
            minute=0,
            second=0,
            microsecond=0,
        )

        if interval == "day":

            return midnight

        if interval == "week":

            return midnight - timedelta(
                days=midnight.weekday()
            )

        if interval == "month":

            return midnight.replace(day=1)

        raise ValueError(
            "Unsupported time-series interval."
        )

    @staticmethod
    def next_bucket(
        value: datetime,
        interval: str,
    ) -> datetime:

        if interval == "day":

            return value + timedelta(days=1)

        if interval == "week":

            return value + timedelta(days=7)

        if interval == "month":

            if value.month == 12:

                return value.replace(
                    year=value.year + 1,
                    month=1,
                    day=1,
                )

            return value.replace(
                month=value.month + 1,
                day=1,
            )

        raise ValueError(
            "Unsupported time-series interval."
        )

    def generate_buckets(
        self,
        request: AnalyticsRequest,
    ):

        start = request.date_range.start

        end = request.date_range.end

        cursor = self.floor_bucket(
            start,
            request.interval,
        )

        while cursor < end:

            following = self.next_bucket(
                cursor,
                request.interval,
            )

            yield (
                cursor,
                max(cursor, start),
                min(following, end),
            )

            cursor = following

    def build_response(
        self,
        *,
        request: AnalyticsRequest,
        rows: list[dict],
        source: str,
    ) -> PaymentTimeSeriesResponse:

        indexed = {}

        for row in rows:

            raw_key = row["bucket_start"]

            key = self.floor_bucket(
                raw_key,
                request.interval,
            )

            if raw_key != key:

                raise ValueError(
                    "Unaligned database bucket."
                )

            if key in indexed:

                raise ValueError(
                    "Duplicate time-series bucket."
                )

            indexed[key] = row

        points = []

        for key, start, end in self.generate_buckets(
            request
        ):

            row = indexed.pop(key, None)

            if row is None:

                row = {

                    "total_payments": 0,

                    "successful_payments": 0,

                    "failed_payments": 0,

                    "successful_payment_value_paise": 0,

                    "failed_payment_value_paise": 0,
                }

            summary = self.aggregation.aggregate_payments(

                total_payments=row["total_payments"],

                successful_payments=row["successful_payments"],

                failed_payments=row["failed_payments"],
            )

            successful_value = row[
                "successful_payment_value_paise"
            ]

            failed_value = row[
                "failed_payment_value_paise"
            ]

            self.calculator.validate_amount(
                successful_value
            )

            self.calculator.validate_amount(
                failed_value
            )

            point = PaymentTimeSeriesPoint(

                bucket_start=start,

                bucket_end=end,

                **summary.model_dump(),

                successful_payment_value_paise=(
                    successful_value
                ),

                failed_payment_value_paise=(
                    failed_value
                ),
            )

            points.append(point)

        if indexed:

            raise ValueError(
                "Database buckets outside requested range."
            )

        totals = self.aggregation.aggregate_payments(

            total_payments=sum(
                point.total_payments
                for point in points
            ),

            successful_payments=sum(
                point.successful_payments
                for point in points
            ),

            failed_payments=sum(
                point.failed_payments
                for point in points
            ),
        )

        response = PaymentTimeSeriesResponse(

            metadata=self.aggregation.build_metadata(

                date_range=request.date_range,

                source=source,

                currency=request.currency,
            ),

            interval=request.interval,

            points=tuple(points),

            totals=totals,

            successful_payment_value_paise=sum(

                point.successful_payment_value_paise

                for point in points
            ),

            failed_payment_value_paise=sum(

                point.failed_payment_value_paise

                for point in points
            ),
        )

        return PaymentTimeSeriesResponse.model_validate_json(

            response.model_dump_json()
        )

    async def get_analytics(
        self,
        *,
        request: AnalyticsRequest,
    ) -> PaymentTimeSeriesResponse:

        request = AnalyticsRequest.model_validate_json(

            request.model_dump_json()
        )

        async with AsyncSessionLocal() as session:

            repository = AnalyticsTimeSeriesRepository(
                session
            )

            rows = await repository.collect(
                request
            )

        # PostgreSQL SUM(bigint) returns a numeric value.
        # Convert exact database amounts into integer paise.
        for row in rows:

            for field in (

                "successful_payment_value_paise",

                "failed_payment_value_paise",
            ):

                value = row[field]

                integer_value = int(value)

                if value != integer_value:

                    raise ValueError(
                        "Non-integer payment amount."
                    )

                row[field] = integer_value

        return self.build_response(

            request=request,

            rows=rows,

            source="DATABASE",
        )


analytics_time_series_service = AnalyticsTimeSeriesService()