"""Define validated payment, revenue and failure analytics."""

from typing import Literal

from pydantic import model_validator

from app.schemas.analytics import (
    AnalyticsBaseModel,
    AnalyticsMetadata,
    AnalyticsDistribution,
    PaymentAnalyticsSummary,
    RevenueAnalyticsSummary,
    FailureAnalyticsSummary,
    Count,
)


class OrderAnalyticsSummary(AnalyticsBaseModel):

    total_orders: Count

    paid_orders: Count

    outstanding_orders: Count

    total_order_value_paise: Count

    paid_amount_paise: Count

    outstanding_amount_paise: Count

    @model_validator(mode="after")
    def validate_orders(self):

        if (
            self.paid_orders + self.outstanding_orders
            != self.total_orders
        ):
            raise ValueError("Invalid order totals.")

        if (
            self.paid_amount_paise
            + self.outstanding_amount_paise
            != self.total_order_value_paise
        ):
            raise ValueError("Invalid order amounts.")

        return self


class PaymentAnalyticsResponse(AnalyticsBaseModel):

    metadata: AnalyticsMetadata

    payments: PaymentAnalyticsSummary

    orders: OrderAnalyticsSummary

    revenue: RevenueAnalyticsSummary

    failures: FailureAnalyticsSummary

    payment_status_distribution: AnalyticsDistribution

    payment_method_distribution: AnalyticsDistribution

    failure_reason_distribution: AnalyticsDistribution

    failure_code_distribution: AnalyticsDistribution

    diagnosis_status_distribution: AnalyticsDistribution

    reporting_basis: Literal[
        "CREATION_DATE_CURRENT_STATE"
    ] = "CREATION_DATE_CURRENT_STATE"

    @model_validator(mode="after")
    def validate_analytics(self):

        total = self.payments.total_payments

        failed = self.payments.failed_payments

        if self.failures.failed_payments != failed:
            raise ValueError("Failure totals mismatch.")

        if self.payment_status_distribution.total != total:
            raise ValueError("Payment status totals mismatch.")

        if self.payment_method_distribution.total != total:
            raise ValueError("Payment method totals mismatch.")

        if self.failure_reason_distribution.total != failed:
            raise ValueError("Failure reason totals mismatch.")

        if self.failure_code_distribution.total != failed:
            raise ValueError("Failure code totals mismatch.")

        if (
            self.diagnosis_status_distribution.total
            != self.failures.diagnosed_failures
        ):
            raise ValueError("Diagnosis totals mismatch.")

        if (
            self.orders.outstanding_amount_paise
            != self.revenue.outstanding_amount_paise
        ):
            raise ValueError("Outstanding amount mismatch.")

        if self.metadata.currency != self.revenue.currency:
            raise ValueError("Currency mismatch.")

        return self