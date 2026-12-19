"""Handles database operations for Razorpay orders."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, case, func, or_, select
from app.core.exceptions import OrderDataConflictError
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Order


class OrderRepository:

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        razorpay_order_id: str,
        amount: int,
        amount_paid: int,
        amount_due: int,
        currency: str,
        status: str,
        attempts: int,
        razorpay_created_at: datetime,
        receipt: str | None = None,
    ) -> Order:
        """Creates a new order record."""

        order = Order(
            razorpay_order_id=razorpay_order_id,
            receipt=receipt,
            amount=amount,
            amount_paid=amount_paid,
            amount_due=amount_due,
            currency=currency,
            status=status,
            attempts=attempts,
            razorpay_created_at=razorpay_created_at,
        )

        self.session.add(order)

        await self.session.flush()
        await self.session.refresh(order)

        return order

    async def get_by_id(
        self,
        order_id: UUID,
    ) -> Order | None:
        """Retrieves an order using its internal UUID."""

        return await self.session.get(
            Order,
            order_id,
        )

    async def get_by_razorpay_id(
        self,
        razorpay_order_id: str,
    ) -> Order | None:
        """Retrieves an order using its Razorpay identifier."""

        statement = select(Order).where(
            Order.razorpay_order_id == razorpay_order_id
        )

        result = await self.session.execute(statement)

        return result.scalar_one_or_none()

    async def upsert(
        self,
        *,
        razorpay_order_id: str,
        amount: int,
        amount_paid: int,
        amount_due: int,
        currency: str,
        status: str,
        attempts: int,
        razorpay_created_at: datetime,
        receipt: str | None = None,
    ) -> Order:
        """Inserts or safely updates an order record."""

        status_ranks = {
            "created": 0,
            "attempted": 1,
            "paid": 2,
        }

        if status not in status_ranks:
            raise ValueError("Invalid order status.")

        statement = insert(Order).values(
            razorpay_order_id=razorpay_order_id,
            receipt=receipt,
            amount=amount,
            amount_paid=amount_paid,
            amount_due=amount_due,
            currency=currency,
            status=status,
            attempts=attempts,
            razorpay_created_at=razorpay_created_at,
        )

        incoming = statement.excluded

        existing_rank = case(
            status_ranks,
            value=Order.status,
            else_=-1,
        )

        incoming_rank = case(
            status_ranks,
            value=incoming.status,
            else_=-1,
        )

        # Reject changes to immutable order information.
        immutable_fields_match = and_(
            Order.amount == incoming.amount,
            Order.currency == incoming.currency,
            Order.razorpay_created_at
            == incoming.razorpay_created_at,
            or_(
                Order.receipt.is_(None),
                incoming.receipt.is_(None),
                Order.receipt == incoming.receipt,
            ),
        )

        # Prevent older snapshots from reversing order progress.
        valid_progress = and_(
            incoming_rank >= existing_rank,
            incoming.amount_paid >= Order.amount_paid,
            incoming.amount_due <= Order.amount_due,
            incoming.attempts >= Order.attempts,
        )

        statement = (
            statement.on_conflict_do_update(
                index_elements=[
                    Order.razorpay_order_id
                ],
                set_={
                    "amount_paid": incoming.amount_paid,
                    "amount_due": incoming.amount_due,
                    "status": incoming.status,
                    "attempts": incoming.attempts,
                    "receipt": func.coalesce(
                        Order.receipt,
                        incoming.receipt,
                    ),
                    "updated_at": func.now(),
                },
                where=and_(
                    immutable_fields_match,
                    valid_progress,
                ),
            )
            .returning(Order)
        )

        result = await self.session.execute(
            statement,
            execution_options={
                "populate_existing": True,
            },
        )

        order = result.scalar_one_or_none()

        if order is not None:
            return order

        # The update was rejected by the conflict conditions.
        existing = await self.get_by_razorpay_id(
            razorpay_order_id
        )

        if existing is None:
            raise RuntimeError(
                "Existing order could not be retrieved."
            )

        await self.session.refresh(existing)

        receipt_conflict = (
            existing.receipt is not None
            and receipt is not None
            and existing.receipt != receipt
        )

        if (
            existing.amount != amount
            or existing.currency != currency
            or existing.razorpay_created_at
            != razorpay_created_at
            or receipt_conflict
        ):
            raise OrderDataConflictError()

        # Return the newer stored state for stale snapshots.
        return existing

    async def list_orders(
        self,
        *,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[Order]:
        """Retrieves orders with filtering and pagination."""

        if not 1 <= limit <= 100:
            raise ValueError(
                "Limit must be between 1 and 100."
            )

        if offset < 0:
            raise ValueError(
                "Offset must be non-negative."
            )

        statement = select(Order)

        if status is not None:
            statement = statement.where(
                Order.status == status
            )

        statement = (
            statement
            .order_by(
                Order.created_at.desc(),
                Order.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )

        result = await self.session.execute(statement)

        return list(result.scalars().all())

    async def count_orders(
        self,
        *,
        status: str | None = None,
    ) -> int:
        """Counts orders matching the supplied filter."""

        statement = select(
            func.count()
        ).select_from(Order)

        if status is not None:
            statement = statement.where(
                Order.status == status
            )

        result = await self.session.execute(statement)

        return result.scalar_one()