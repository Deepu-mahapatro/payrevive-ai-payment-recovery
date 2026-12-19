"""Verifies database-backed order and payment queries."""

import asyncio

from sqlalchemy import func, select

from app.db.models import Order, Payment

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.schemas.pagination import (
    build_pagination_metadata,
)

from app.services.transaction_query_service import (
    list_stored_orders,
    list_stored_payments,
)


passed_tests = 0


def check(
    condition: bool,
    description: str,
) -> None:
    """Checks and reports a verification result."""

    global passed_tests

    if not condition:

        print(
            f"{passed_tests + 1}. "
            f"{description}: FAILED"
        )

        raise AssertionError(description)

    passed_tests += 1

    print(
        f"{passed_tests}. "
        f"{description}: PASSED"
    )


async def get_database_counts() -> tuple[int, int]:
    """Returns the current database record counts."""

    async with AsyncSessionLocal() as session:

        order_count = await session.scalar(
            select(func.count()).select_from(Order)
        )

        payment_count = await session.scalar(
            select(func.count()).select_from(Payment)
        )

        return (
            int(order_count or 0),
            int(payment_count or 0),
        )


def verify_pagination() -> None:
    """Verifies pagination metadata calculations."""

    metadata = build_pagination_metadata(
        total=25,
        limit=10,
        offset=0,
        count=10,
    )

    check(
        metadata.total == 25,
        "Pagination total",
    )

    check(
        metadata.count == 10,
        "Pagination returned count",
    )

    check(
        metadata.has_next is True,
        "Next page detection",
    )

    check(
        metadata.has_previous is False,
        "First page detection",
    )

    metadata = build_pagination_metadata(
        total=25,
        limit=10,
        offset=20,
        count=5,
    )

    check(
        metadata.has_next is False,
        "Last page detection",
    )

    check(
        metadata.has_previous is True,
        "Previous page detection",
    )

    metadata = build_pagination_metadata(
        total=0,
        limit=20,
        offset=0,
        count=0,
    )

    check(
        metadata.count == 0
        and metadata.has_next is False
        and metadata.has_previous is False,
        "Empty result pagination",
    )


async def verify_order_queries(
    expected_total: int,
) -> None:
    """Verifies stored order retrieval and filtering."""

    async with AsyncSessionLocal() as session:

        response = await list_stored_orders(
            session,
            limit=20,
            offset=0,
        )

    check(
        response.pagination.total == expected_total,
        "Order total matches PostgreSQL",
    )

    check(
        response.pagination.count
        == len(response.items),
        "Order returned count",
    )

    check(
        len(response.items) <= 20,
        "Order pagination limit",
    )

    check(
        all(
            item.order_id.startswith("order_")
            for item in response.items
        ),
        "Order response identifiers",
    )

    async with AsyncSessionLocal() as session:

        response = await list_stored_orders(
            session,
            status="paid",
            limit=100,
            offset=0,
        )

    async with AsyncSessionLocal() as session:

        expected_paid = await session.scalar(
            select(func.count())
            .select_from(Order)
            .where(Order.status == "paid")
        )

    check(
        response.pagination.total == expected_paid
        and all(
            item.status == "paid"
            for item in response.items
        ),
        "Paid order filtering",
    )

    async with AsyncSessionLocal() as session:

        response = await list_stored_orders(
            session,
            status="attempted",
            limit=100,
            offset=0,
        )

    async with AsyncSessionLocal() as session:

        expected_attempted = await session.scalar(
            select(func.count())
            .select_from(Order)
            .where(Order.status == "attempted")
        )

    check(
        response.pagination.total == expected_attempted
        and all(
            item.status == "attempted"
            for item in response.items
        ),
        "Attempted order filtering",
    )

    async with AsyncSessionLocal() as session:

        response = await list_stored_orders(
            session,
            limit=1,
            offset=0,
        )

    check(
        len(response.items) == min(1, expected_total),
        "Single order page",
    )

    async with AsyncSessionLocal() as session:

        response = await list_stored_orders(
            session,
            limit=10,
            offset=expected_total + 1,
        )

    check(
        len(response.items) == 0
        and response.pagination.total == expected_total
        and response.pagination.has_next is False,
        "Order offset beyond available records",
    )


async def verify_payment_queries(
    expected_total: int,
) -> None:
    """Verifies stored payment retrieval and filtering."""

    async with AsyncSessionLocal() as session:

        response = await list_stored_payments(
            session,
            limit=20,
            offset=0,
        )

    check(
        response.pagination.total == expected_total,
        "Payment total matches PostgreSQL",
    )

    check(
        response.pagination.count
        == len(response.items),
        "Payment returned count",
    )

    check(
        len(response.items) <= 20,
        "Payment pagination limit",
    )

    check(
        all(
            item.payment_id.startswith("pay_")
            for item in response.items
        ),
        "Payment response identifiers",
    )

    payment_ids = [
        item.payment_id
        for item in response.items
    ]

    async with AsyncSessionLocal() as session:

        statement = (
            select(
                Payment.razorpay_payment_id,
                Order.razorpay_order_id,
            )
            .select_from(Payment)
            .outerjoin(
                Order,
                Payment.order_id == Order.id,
            )
            .where(
                Payment.razorpay_payment_id.in_(
                    payment_ids
                )
            )
        )

        result = await session.execute(statement)

        expected_mapping = dict(result.all())

    check(
        all(
            item.payment_id in expected_mapping
            and item.order_id
            == expected_mapping[item.payment_id]
            for item in response.items
        ),
        "Payment order relationship mapping",
    )

    async with AsyncSessionLocal() as session:

        response = await list_stored_payments(
            session,
            status="failed",
            limit=100,
            offset=0,
        )

    async with AsyncSessionLocal() as session:

        expected_failed = await session.scalar(
            select(func.count())
            .select_from(Payment)
            .where(Payment.status == "failed")
        )

    check(
        response.pagination.total == expected_failed
        and all(
            item.status == "failed"
            for item in response.items
        ),
        "Failed payment filtering",
    )

    async with AsyncSessionLocal() as session:

        response = await list_stored_payments(
            session,
            status="captured",
            limit=100,
            offset=0,
        )

    async with AsyncSessionLocal() as session:

        expected_captured = await session.scalar(
            select(func.count())
            .select_from(Payment)
            .where(Payment.status == "captured")
        )

    check(
        response.pagination.total == expected_captured
        and all(
            item.status == "captured"
            for item in response.items
        ),
        "Captured payment filtering",
    )

    async with AsyncSessionLocal() as session:

        response = await list_stored_payments(
            session,
            method="card",
            limit=100,
            offset=0,
        )

    async with AsyncSessionLocal() as session:

        expected_card = await session.scalar(
            select(func.count())
            .select_from(Payment)
            .where(Payment.method == "card")
        )

    check(
        response.pagination.total == expected_card
        and all(
            item.method == "card"
            for item in response.items
        ),
        "Payment method filtering",
    )

    async with AsyncSessionLocal() as session:

        response = await list_stored_payments(
            session,
            status="failed",
            method="card",
            limit=100,
            offset=0,
        )

    async with AsyncSessionLocal() as session:

        expected_combined = await session.scalar(
            select(func.count())
            .select_from(Payment)
            .where(
                Payment.status == "failed",
                Payment.method == "card",
            )
        )

    check(
        response.pagination.total == expected_combined
        and all(
            item.status == "failed"
            and item.method == "card"
            for item in response.items
        ),
        "Combined payment filtering",
    )

    async with AsyncSessionLocal() as session:

        response = await list_stored_payments(
            session,
            limit=10,
            offset=expected_total + 1,
        )

    check(
        len(response.items) == 0
        and response.pagination.total == expected_total
        and response.pagination.has_next is False,
        "Payment offset beyond available records",
    )


async def main() -> None:
    """Runs all database query verification checks."""

    print("=" * 60)
    print("DATABASE TRANSACTION QUERY VERIFICATION")
    print("=" * 60)

    try:

        before_counts = await get_database_counts()

        print(
            f"Stored orders: {before_counts[0]}"
        )

        print(
            f"Stored payments: {before_counts[1]}"
        )

        print("-" * 60)

        verify_pagination()

        await verify_order_queries(
            before_counts[0]
        )

        await verify_payment_queries(
            before_counts[1]
        )

        after_counts = await get_database_counts()

        check(
            before_counts == after_counts,
            "Database record counts unchanged",
        )

        print("=" * 60)
        print("VERIFICATION SUMMARY")
        print("=" * 60)

        print(
            f"Total tests: {passed_tests}/26 PASSED"
        )

        print("Order queries: VERIFIED")
        print("Payment queries: VERIFIED")
        print("Pagination: VERIFIED")
        print("Filtering: VERIFIED")
        print("Order relationships: VERIFIED")
        print("Record counts unchanged: VERIFIED")
        print("All transaction query tests passed.")

    finally:

        await close_database_connection()

        print("Database connections released.")


if __name__ == "__main__":

    asyncio.run(main())