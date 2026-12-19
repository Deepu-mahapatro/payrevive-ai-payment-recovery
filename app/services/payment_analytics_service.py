"""Build database-backed payment analytics responses."""

from app.db.session import AsyncSessionLocal

from app.schemas.analytics import AnalyticsRequest

from app.schemas.payment_analytics import (
    OrderAnalyticsSummary,
    PaymentAnalyticsResponse,
)

from app.repositories.payment_analytics_repository import (
    PaymentAnalyticsRepository,
)

from app.services.analytics_aggregation_service import (
    analytics_aggregation_service,
)


class PaymentAnalyticsService:

    def __init__(self):

        self.aggregation = (
            analytics_aggregation_service
        )

    def build_response(
        self,
        *,
        request: AnalyticsRequest,
        data: dict,
        source: str,
    ) -> PaymentAnalyticsResponse:

        payment_data = data["payments"]

        order_data = data["orders"]

        payments = self.aggregation.aggregate_payments(

            total_payments=(
                payment_data["total_payments"]
            ),

            successful_payments=(
                payment_data["successful_payments"]
            ),

            failed_payments=(
                payment_data["failed_payments"]
            ),
        )

        orders = OrderAnalyticsSummary(
            **order_data
        )

        revenue = self.aggregation.aggregate_revenue(

            successful_payment_amounts=[
                payment_data[
                    "successful_payment_value_paise"
                ]
            ],

            failed_payment_amounts=[
                payment_data[
                    "failed_payment_value_paise"
                ]
            ],

            outstanding_order_amounts=[
                order_data["outstanding_amount_paise"]
            ],

            currency=request.currency,
        )

        failures = self.aggregation.aggregate_failures(

            failed_payments=(
                payments.failed_payments
            ),

            diagnosed_failures=(
                data["diagnosed_failures"]
            ),
        )

        metadata = self.aggregation.build_metadata(

            date_range=request.date_range,

            source=source,

            currency=request.currency,
        )

        response = PaymentAnalyticsResponse(

            metadata=metadata,

            payments=payments,

            orders=orders,

            revenue=revenue,

            failures=failures,

            payment_status_distribution=(
                self.aggregation.aggregate_distribution(
                    counts=data["payment_status"]
                )
            ),

            payment_method_distribution=(
                self.aggregation.aggregate_distribution(
                    counts=data["payment_method"]
                )
            ),

            failure_reason_distribution=(
                self.aggregation.aggregate_distribution(
                    counts=data["failure_reason"]
                )
            ),

            failure_code_distribution=(
                self.aggregation.aggregate_distribution(
                    counts=data["failure_code"]
                )
            ),

            diagnosis_status_distribution=(
                self.aggregation.aggregate_distribution(
                    counts=data["diagnosis_status"]
                )
            ),
        )

        return PaymentAnalyticsResponse.model_validate_json(
            response.model_dump_json()
        )

    async def get_analytics(
        self,
        *,
        request: AnalyticsRequest,
    ) -> PaymentAnalyticsResponse:

        request = AnalyticsRequest.model_validate_json(
            request.model_dump_json()
        )

        async with AsyncSessionLocal() as session:

            repository = PaymentAnalyticsRepository(
                session
            )

            data = await repository.collect(
                request
            )

        return self.build_response(

            request=request,

            data=data,

            source="DATABASE",
        )


payment_analytics_service = PaymentAnalyticsService()