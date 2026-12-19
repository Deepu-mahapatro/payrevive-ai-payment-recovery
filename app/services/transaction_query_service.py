"""Retrieves stored orders and payments from PostgreSQL."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DatabasePersistenceError

from app.db.models import Order

from app.repositories import (
    OrderRepository,
    PaymentRepository,
)

from app.schemas.order import OrderListResponse
from app.schemas.payment import PaymentListResponse

from app.schemas.pagination import (
    build_pagination_metadata,
)

from app.services.razorpay_service import (
    database_transaction,
    build_order_response,
    build_payment_response,
)


async def list_stored_orders(
    session: AsyncSession,
    *,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> OrderListResponse:
    """Returns paginated orders directly from PostgreSQL."""

    async with database_transaction(session):

        repository = OrderRepository(session)

        # Count all orders matching the supplied filter.
        total = await repository.count_orders(
            status=status,
        )

        # Retrieve only the requested page.
        orders = await repository.list_orders(
            status=status,
            limit=limit,
            offset=offset,
        )

        items = [
            build_order_response(order)
            for order in orders
        ]

        pagination = build_pagination_metadata(
            total=total,
            limit=limit,
            offset=offset,
            count=len(items),
        )

        response = OrderListResponse(
            pagination=pagination,
            items=items,
        )

    return response


async def list_stored_payments(
    session: AsyncSession,
    *,
    status: str | None = None,
    method: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> PaymentListResponse:
    """Returns paginated payments directly from PostgreSQL."""

    async with database_transaction(session):

        repository = PaymentRepository(session)

        # Count all payments matching the supplied filters.
        total = await repository.count_payments(
            status=status,
            method=method,
        )

        payments = await repository.list_payments(
            status=status,
            method=method,
            limit=limit,
            offset=offset,
        )

        # Collect internal order identifiers for this page.
        order_ids = {
            payment.order_id
            for payment in payments
            if payment.order_id is not None
        }

        order_mapping = {}

        # Retrieve related Razorpay order IDs in one query.
        if order_ids:

            statement = select(
                Order.id,
                Order.razorpay_order_id,
            ).where(
                Order.id.in_(order_ids)
            )

            result = await session.execute(statement)

            order_mapping = {
                internal_id: razorpay_order_id
                for internal_id, razorpay_order_id
                in result.all()
            }

        items = []

        for payment in payments:

            razorpay_order_id = None

            if payment.order_id is not None:

                razorpay_order_id = order_mapping.get(
                    payment.order_id
                )

                if razorpay_order_id is None:

                    raise DatabasePersistenceError(
                        "Associated payment order was not found."
                    )

            item = build_payment_response(
                payment,
                razorpay_order_id,
            )

            items.append(item)

        pagination = build_pagination_metadata(
            total=total,
            limit=limit,
            offset=offset,
            count=len(items),
        )

        response = PaymentListResponse(
            pagination=pagination,
            items=items,
        )

    return response