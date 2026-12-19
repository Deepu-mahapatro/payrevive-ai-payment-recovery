"""Prepare recovery eligibility from persistent payment records."""

import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Payment,
    Order,
    Prediction,
)

from app.core.exceptions import (
    ResourceNotFoundError,
)

from app.recovery.eligibility import (
    evaluate_recovery_eligibility,
)

from app.schemas.recovery_context import (
    RecoveryOperationalContext,
    RecoveryEligibilityResult,
)


PAYMENT_ID_PATTERN = re.compile(
    r"^pay_[A-Za-z0-9_-]{1,96}$"
)


class RecoveryContextService:

    async def prepare_context(
        self,
        session: AsyncSession,
        *,
        payment_id: str,
    ) -> RecoveryEligibilityResult:

        if (
            not isinstance(payment_id, str)
            or not PAYMENT_ID_PATTERN.fullmatch(
                payment_id
            )
        ):

            raise ValueError(
                "Invalid payment identifier."
            )

        statement = (
            select(
                Payment,
                Order,
                Prediction,
            )
            .select_from(Payment)
            .outerjoin(
                Order,
                Payment.order_id == Order.id,
            )
            .outerjoin(
                Prediction,
                Prediction.payment_id == Payment.id,
            )
            .where(
                Payment.razorpay_payment_id
                == payment_id
            )
            .execution_options(
                populate_existing=True
            )
        )

        result = await session.execute(
            statement
        )

        row = result.one_or_none()

        if row is None:

            raise ResourceNotFoundError(
                "Payment record not found."
            )

        payment, order, prediction = row

        # Unknown operational facts remain unverified.

        operation = RecoveryOperationalContext()

        return evaluate_recovery_eligibility(
            payment=payment,
            order=order,
            prediction=prediction,
            operation=operation,
        )


recovery_context_service = RecoveryContextService()