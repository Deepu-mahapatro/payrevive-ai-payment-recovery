"""Handles database operations for Razorpay payments."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from app.core.exceptions import PaymentDataConflictError
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Payment


class PaymentRepository:

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        razorpay_payment_id: str,
        amount: int,
        currency: str,
        status: str,
        captured: bool,
        razorpay_created_at: datetime,
        order_id: UUID | None = None,
        method: str | None = None,
        bank: str | None = None,
        card_network: str | None = None,
        card_type: str | None = None,
        card_issuer: str | None = None,
        international: bool | None = None,
        error_code: str | None = None,
        error_description: str | None = None,
        error_source: str | None = None,
        error_step: str | None = None,
        error_reason: str | None = None,
    ) -> Payment:
        """Creates a new payment record."""

        payment = Payment(
            razorpay_payment_id=razorpay_payment_id,
            order_id=order_id,
            amount=amount,
            currency=currency,
            method=method,
            status=status,
            captured=captured,
            bank=bank,
            card_network=card_network,
            card_type=card_type,
            card_issuer=card_issuer,
            international=international,
            error_code=error_code,
            error_description=error_description,
            error_source=error_source,
            error_step=error_step,
            error_reason=error_reason,
            razorpay_created_at=razorpay_created_at,
        )

        self.session.add(payment)

        await self.session.flush()
        await self.session.refresh(payment)

        return payment

    async def get_by_id(
        self,
        payment_id: UUID,
    ) -> Payment | None:
        """Retrieves a payment using its internal UUID."""

        return await self.session.get(
            Payment,
            payment_id,
        )

    async def get_by_razorpay_id(
        self,
        razorpay_payment_id: str,
    ) -> Payment | None:
        """Retrieves a payment using its Razorpay identifier."""

        statement = select(Payment).where(
            Payment.razorpay_payment_id
            == razorpay_payment_id
        )

        result = await self.session.execute(statement)

        return result.scalar_one_or_none()

    async def upsert(
        self,
        *,
        razorpay_payment_id: str,
        amount: int,
        currency: str,
        status: str,
        captured: bool,
        razorpay_created_at: datetime,
        order_id: UUID | None = None,
        method: str | None = None,
        bank: str | None = None,
        card_network: str | None = None,
        card_type: str | None = None,
        card_issuer: str | None = None,
        international: bool | None = None,
        error_code: str | None = None,
        error_description: str | None = None,
        error_source: str | None = None,
        error_step: str | None = None,
        error_reason: str | None = None,
    ) -> Payment:
        """Inserts or safely updates payment information."""

        valid_statuses = {
            "created",
            "authorized",
            "captured",
            "failed",
            "refunded",
        }

        if status not in valid_statuses:
            raise ValueError("Invalid payment status.")

        if captured != (
            status in {"captured", "refunded"}
        ):
            raise ValueError(
                "Payment status and captured flag conflict."
            )

        statement = insert(Payment).values(
            razorpay_payment_id=razorpay_payment_id,
            order_id=order_id,
            amount=amount,
            currency=currency,
            status=status,
            captured=captured,
            method=method,
            bank=bank,
            card_network=card_network,
            card_type=card_type,
            card_issuer=card_issuer,
            international=international,
            error_code=error_code,
            error_description=error_description,
            error_source=error_source,
            error_step=error_step,
            error_reason=error_reason,
            razorpay_created_at=razorpay_created_at,
        )

        incoming = statement.excluded

        # Original payment identity must remain consistent.
        immutable_fields_match = and_(
            Payment.amount == incoming.amount,

            Payment.currency == incoming.currency,

            Payment.razorpay_created_at
            == incoming.razorpay_created_at,

            or_(
                Payment.order_id.is_(None),
                incoming.order_id.is_(None),
                Payment.order_id == incoming.order_id,
            ),
        )

        # Allow valid progression and late authorization.
        valid_transition = or_(

            Payment.status == incoming.status,

            and_(
                Payment.status == "created",
                incoming.status.in_([
                    "authorized",
                    "captured",
                    "failed",
                    "refunded",
                ]),
            ),

            and_(
                Payment.status == "failed",
                incoming.status.in_([
                    "authorized",
                    "captured",
                    "refunded",
                ]),
            ),

            and_(
                Payment.status == "authorized",
                incoming.status.in_([
                    "captured",
                    "refunded",
                ]),
            ),

            and_(
                Payment.status == "captured",
                incoming.status == "refunded",
            ),
        )

        statement = (
            statement.on_conflict_do_update(

                index_elements=[
                    Payment.razorpay_payment_id
                ],

                set_={
                    "order_id": func.coalesce(
                        Payment.order_id,
                        incoming.order_id,
                    ),

                    "status": incoming.status,

                    "captured": incoming.captured,

                    "method": func.coalesce(
                        incoming.method,
                        Payment.method,
                    ),

                    "bank": func.coalesce(
                        incoming.bank,
                        Payment.bank,
                    ),

                    "card_network": func.coalesce(
                        incoming.card_network,
                        Payment.card_network,
                    ),

                    "card_type": func.coalesce(
                        incoming.card_type,
                        Payment.card_type,
                    ),

                    "card_issuer": func.coalesce(
                        incoming.card_issuer,
                        Payment.card_issuer,
                    ),

                    "international": func.coalesce(
                        incoming.international,
                        Payment.international,
                    ),

                    "error_code": incoming.error_code,

                    "error_description": (
                        incoming.error_description
                    ),

                    "error_source": incoming.error_source,

                    "error_step": incoming.error_step,

                    "error_reason": incoming.error_reason,

                    "updated_at": func.now(),
                },

                where=and_(
                    immutable_fields_match,
                    valid_transition,
                ),
            )
            .returning(Payment)
        )

        result = await self.session.execute(
            statement,
            execution_options={
                "populate_existing": True,
            },
        )

        payment = result.scalar_one_or_none()

        if payment is not None:
            return payment

        # Determine why the update was rejected.
        existing = await self.get_by_razorpay_id(
            razorpay_payment_id
        )

        if existing is None:
            raise RuntimeError(
                "Existing payment could not be retrieved."
            )

        await self.session.refresh(existing)

        order_conflict = (
            existing.order_id is not None
            and order_id is not None
            and existing.order_id != order_id
        )

        if (
            existing.amount != amount
            or existing.currency != currency
            or existing.razorpay_created_at
            != razorpay_created_at
            or order_conflict
        ):
            raise PaymentDataConflictError()

        # Preserve the newer stored payment state.
        return existing

    async def get_by_order_id(
        self,
        order_id: UUID,
    ) -> list[Payment]:
        """Retrieves payment attempts associated with an order."""

        statement = (
            select(Payment)
            .where(Payment.order_id == order_id)
            .order_by(
                Payment.razorpay_created_at.asc(),
                Payment.id.asc(),
            )
        )

        result = await self.session.execute(statement)

        return list(result.scalars().all())

    async def list_payments(
        self,
        *,
        status: str | None = None,
        method: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[Payment]:
        """Retrieves filtered and paginated payment records."""

        if not 1 <= limit <= 100:
            raise ValueError(
                "Limit must be between 1 and 100."
            )

        if offset < 0:
            raise ValueError(
                "Offset must be non-negative."
            )

        statement = select(Payment)

        if status is not None:
            statement = statement.where(
                Payment.status == status
            )

        if method is not None:
            statement = statement.where(
                Payment.method == method
            )

        statement = (
            statement
            .order_by(
                Payment.created_at.desc(),
                Payment.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )

        result = await self.session.execute(statement)

        return list(result.scalars().all())

    async def count_payments(
        self,
        *,
        status: str | None = None,
        method: str | None = None,
    ) -> int:
        """Counts payments matching the supplied filters."""

        statement = select(
            func.count()
        ).select_from(Payment)

        if status is not None:
            statement = statement.where(
                Payment.status == status
            )

        if method is not None:
            statement = statement.where(
                Payment.method == method
            )

        result = await self.session.execute(statement)

        return result.scalar_one()