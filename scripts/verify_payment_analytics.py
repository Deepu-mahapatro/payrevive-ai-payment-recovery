"""Verify controlled and database-backed payment analytics."""

import asyncio

from copy import deepcopy

from datetime import (
    datetime,
    timedelta,
    timezone,
)

from decimal import Decimal

from sqlalchemy import select

from app.db.models.payment import Payment
from app.db.models.order import Order
from app.db.models.prediction import Prediction

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.schemas.analytics import (
    AnalyticsRequest,
    AnalyticsDateRange,
)

from app.schemas.payment_analytics import (
    PaymentAnalyticsResponse,
)

from app.services.payment_analytics_service import (
    payment_analytics_service,
)


class Verification:

    def __init__(self):

        self.passed = 0

        self.failed = 0

    def check(self, description, condition):

        if condition:

            self.passed += 1

            print(f"[PASSED] {description}")

        else:

            self.failed += 1

            print(f"[FAILED] {description}")

    def rejects(self, description, operation):

        try:

            operation()

        except (ValueError, TypeError):

            self.check(description, True)

        else:

            self.check(description, False)

    def finish(self):

        print("\n" + "=" * 65)

        print("PAYMENT ANALYTICS VERIFICATION")

        print("=" * 65)

        print(
            f"Total checks  : "
            f"{self.passed + self.failed}"
        )

        print(f"Passed        : {self.passed}")

        print(f"Failed        : {self.failed}")

        print(
            "Status        : "
            + (
                "PASSED"
                if self.failed == 0
                else "FAILED"
            )
        )

        return 0 if self.failed == 0 else 1


service = payment_analytics_service


def controlled_data():

    return {

        "payments": {

            "total_payments": 100,

            "successful_payments": 70,

            "failed_payments": 20,

            "successful_payment_value_paise": 700000,

            "failed_payment_value_paise": 200000,
        },

        "orders": {

            "total_orders": 80,

            "paid_orders": 60,

            "outstanding_orders": 20,

            "total_order_value_paise": 1000000,

            "paid_amount_paise": 750000,

            "outstanding_amount_paise": 250000,
        },

        "diagnosed_failures": 15,

        "payment_status": {

            "captured": 70,

            "failed": 20,

            "authorized": 10,
        },

        "payment_method": {

            "upi": 50,

            "card": 30,

            "netbanking": 20,
        },

        "failure_reason": {

            "insufficient_funds": 10,

            "bank_declined": 5,

            "UNKNOWN": 5,
        },

        "failure_code": {

            "BAD_REQUEST_ERROR": 15,

            "UNKNOWN": 5,
        },

        "diagnosis_status": {

            "ACCEPTED": 10,

            "UNCERTAIN": 3,

            "BLOCKED": 2,
        },
    }


def verify_controlled(v):

    request = AnalyticsRequest()

    data = controlled_data()

    response = service.build_response(

        request=request,

        data=data,

        source="CONTROLLED_TEST",
    )

    payment_checks = {

        "total_payments": 100,

        "successful_payments": 70,

        "failed_payments": 20,

        "other_payments": 10,

        "payment_success_rate": Decimal("70.00"),

        "payment_failure_rate": Decimal("20.00"),
    }

    for field, expected in payment_checks.items():

        v.check(

            f"Controlled payment: {field}",

            getattr(response.payments, field)
            == expected,
        )

    for field, expected in data["orders"].items():

        v.check(

            f"Controlled order: {field}",

            getattr(response.orders, field)
            == expected,
        )

    revenue_checks = {

        "successful_payment_value_paise": 700000,

        "failed_payment_value_paise": 200000,

        "outstanding_amount_paise": 250000,

        "verified_recovered_amount_paise": 0,
    }

    for field, expected in revenue_checks.items():

        v.check(

            f"Controlled revenue: {field}",

            getattr(response.revenue, field)
            == expected,
        )

    v.check(

        "Controlled diagnosed failures",

        response.failures.diagnosed_failures == 15,
    )

    v.check(

        "Controlled diagnosis coverage",

        response.failures.diagnosis_coverage
        == Decimal("75.00"),
    )

    distributions = {

        "payment_status_distribution": 100,

        "payment_method_distribution": 100,

        "failure_reason_distribution": 20,

        "failure_code_distribution": 20,

        "diagnosis_status_distribution": 15,
    }

    for field, expected in distributions.items():

        v.check(

            f"Controlled distribution: {field}",

            getattr(response, field).total
            == expected,
        )

    v.check(

        "Controlled source preserved",

        response.metadata.source
        == "CONTROLLED_TEST",
    )

    v.check(

        "Controlled JSON round-trip",

        PaymentAnalyticsResponse.model_validate_json(
            response.model_dump_json()
        ) == response,
    )

    invalid_cases = (

        (
            "payments",
            "successful_payments",
            90,
        ),

        (
            "payments",
            "failed_payments",
            -1,
        ),

        (
            "orders",
            "total_orders",
            81,
        ),

        (
            "orders",
            "paid_amount_paise",
            1,
        ),

        (
            "payment_status",
            "captured",
            71,
        ),

        (
            "payment_method",
            "upi",
            51,
        ),

        (
            "failure_reason",
            "UNKNOWN",
            6,
        ),

        (
            "failure_code",
            "UNKNOWN",
            6,
        ),

        (
            "diagnosis_status",
            "BLOCKED",
            3,
        ),
    )

    for section, field, value in invalid_cases:

        invalid = deepcopy(data)

        invalid[section][field] = value

        v.rejects(

            f"Invalid analytics rejected: "
            f"{section}.{field}",

            lambda invalid=invalid:
                service.build_response(

                    request=request,

                    data=invalid,

                    source="CONTROLLED_TEST",
                ),
        )

    invalid = deepcopy(data)

    invalid["diagnosed_failures"] = 21

    v.rejects(

        "Diagnosed failures exceed failed payments",

        lambda: service.build_response(

            request=request,

            data=invalid,

            source="CONTROLLED_TEST",
        ),
    )


async def verify_database(v):

    request = AnalyticsRequest()

    response = await service.get_analytics(
        request=request
    )

    v.check(

        "Database source",

        response.metadata.source == "DATABASE",
    )

    v.check(

        "Database currency",

        response.metadata.currency == "INR",
    )

    v.check(

        "Read-only analytics",

        response.metadata.read_only is True,
    )

    v.check(

        "Database reporting range preserved",

        response.metadata.date_range
        == request.date_range,
    )

    start = request.date_range.start

    end = request.date_range.end

    async with AsyncSessionLocal() as session:

        payment_result = await session.execute(

            select(

                Payment.id,

                Payment.amount,

                Payment.status,

                Payment.captured,
            )

            .where(

                Payment.currency == "INR",

                Payment.razorpay_created_at >= start,

                Payment.razorpay_created_at < end,
            )
        )

        payments = payment_result.all()

        order_result = await session.execute(

            select(

                Order.id,

                Order.amount,

                Order.amount_paid,

                Order.amount_due,
            )

            .where(

                Order.currency == "INR",

                Order.razorpay_created_at >= start,

                Order.razorpay_created_at < end,
            )
        )

        orders = order_result.all()

        diagnosis_result = await session.execute(

            select(Prediction.payment_id)

            .join(

                Payment,

                Prediction.payment_id == Payment.id,
            )

            .where(

                Payment.currency == "INR",

                Payment.status == "failed",

                Payment.razorpay_created_at >= start,

                Payment.razorpay_created_at < end,
            )
        )

        diagnosed = set(
            diagnosis_result.scalars().all()
        )

    successful = [

        row for row in payments

        if row.status == "captured"
        and row.captured is True
    ]

    failed = [

        row for row in payments

        if row.status == "failed"
    ]

    checks = (

        (
            "Database payment count",

            response.payments.total_payments
            == len(payments),
        ),

        (
            "Database successful payment count",

            response.payments.successful_payments
            == len(successful),
        ),

        (
            "Database failed payment count",

            response.payments.failed_payments
            == len(failed),
        ),

        (
            "Database other payment count",

            response.payments.other_payments
            == len(payments)
            - len(successful)
            - len(failed),
        ),

        (
            "Database successful payment value",

            response.revenue.successful_payment_value_paise
            == sum(row.amount for row in successful),
        ),

        (
            "Database failed payment value",

            response.revenue.failed_payment_value_paise
            == sum(row.amount for row in failed),
        ),

        (
            "Database distinct order count",

            response.orders.total_orders
            == len({row.id for row in orders}),
        ),

        (
            "Database total order value",

            response.orders.total_order_value_paise
            == sum(row.amount for row in orders),
        ),

        (
            "Database paid order amount",

            response.orders.paid_amount_paise
            == sum(row.amount_paid for row in orders),
        ),

        (
            "Database outstanding amount",

            response.revenue.outstanding_amount_paise
            == sum(row.amount_due for row in orders),
        ),

        (
            "Database paid order count",

            response.orders.paid_orders
            == sum(
                row.amount_due == 0
                for row in orders
            ),
        ),

        (
            "Database outstanding order count",

            response.orders.outstanding_orders
            == sum(
                row.amount_due > 0
                for row in orders
            ),
        ),

        (
            "Database diagnosed failures",

            response.failures.diagnosed_failures
            == len(diagnosed),
        ),

        (
            "Database payment status distribution",

            response.payment_status_distribution.total
            == len(payments),
        ),

        (
            "Database payment method distribution",

            response.payment_method_distribution.total
            == len(payments),
        ),

        (
            "Database failure reason distribution",

            response.failure_reason_distribution.total
            == len(failed),
        ),

        (
            "Database failure code distribution",

            response.failure_code_distribution.total
            == len(failed),
        ),

        (
            "Database diagnosis distribution",

            response.diagnosis_status_distribution.total
            == len(diagnosed),
        ),

        (
            "No unverified recovered revenue",

            response.revenue.verified_recovered_amount_paise
            == 0,
        ),

        (
            "Live learning remains disabled",

            response.metadata.live_learning_enabled
            is False,
        ),

        (
            "Execution remains unauthorized",

            response.metadata.execution_authorized
            is False,
        ),

        (
            "Database JSON round-trip",

            PaymentAnalyticsResponse.model_validate_json(
                response.model_dump_json()
            ) == response,
        ),
    )

    for description, condition in checks:

        v.check(description, condition)

    print("\nDATABASE PAYMENT ANALYTICS")

    print("-" * 65)

    print(
        response.model_dump_json(indent=2)
    )


async def verify_empty_range(v):

    start = datetime(
        1900, 1, 1,
        tzinfo=timezone.utc,
    )

    request = AnalyticsRequest(

        date_range=AnalyticsDateRange(

            start=start,

            end=start + timedelta(days=1),
        )
    )

    response = await service.get_analytics(
        request=request
    )

    checks = (

        (
            "Empty range payment count",

            response.payments.total_payments == 0,
        ),

        (
            "Empty range order count",

            response.orders.total_orders == 0,
        ),

        (
            "Empty range success rate",

            response.payments.payment_success_rate
            is None,
        ),

        (
            "Empty range failure rate",

            response.payments.payment_failure_rate
            is None,
        ),

        (
            "Empty range diagnosis coverage",

            response.failures.diagnosis_coverage
            is None,
        ),

        (
            "Empty range revenue",

            response.revenue.successful_payment_value_paise
            == 0,
        ),

        (
            "Empty range outstanding amount",

            response.revenue.outstanding_amount_paise
            == 0,
        ),

        (
            "Empty range distributions",

            all(

                distribution.total == 0

                and distribution.items == ()

                for distribution in (

                    response.payment_status_distribution,

                    response.payment_method_distribution,

                    response.failure_reason_distribution,

                    response.failure_code_distribution,

                    response.diagnosis_status_distribution,
                )
            ),
        ),
    )

    for description, condition in checks:

        v.check(description, condition)


async def main():

    verification = Verification()

    print("PAYMENT ANALYTICS VERIFICATION\n")

    try:

        verify_controlled(verification)

        await verify_database(verification)

        await verify_empty_range(verification)

    except Exception as exc:

        verification.check(

            f"Unexpected error: "
            f"{type(exc).__name__}: {exc}",

            False,
        )

    finally:

        await close_database_connection()

    return verification.finish()


if __name__ == "__main__":

    raise SystemExit(
        asyncio.run(main())
    )