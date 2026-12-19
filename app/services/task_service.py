"""Prepare failed payments and enqueue ML diagnosis."""

import logging
from typing import Any

from sqlalchemy import select

from app.db.models.payment import Payment
from app.db.models.order import Order
from app.db.session import AsyncSessionLocal

from app.features.payment_features import (
    build_payment_context,
)

from app.services.feature_service_v2 import feature_service_v2
from app.services.outbox_service import outbox_service


logger = logging.getLogger(__name__)


class TaskService:

    async def process_payment_failure(
        self,
        *,
        payment_id: str,
    ) -> dict[str, Any]:

        if (
            not isinstance(payment_id, str)
            or not payment_id.startswith("pay_")
            or not 5 <= len(payment_id) <= 100
        ):
            raise ValueError(
                "Invalid payment identifier"
            )

        async with AsyncSessionLocal() as session:

            async with session.begin():

                result = await session.execute(
                    select(Payment, Order)
                    .outerjoin(
                        Order,
                        Payment.order_id == Order.id,
                    )
                    .where(
                        Payment.razorpay_payment_id
                        == payment_id
                    )
                )

                record = result.one_or_none()

                if record is None:
                    raise LookupError(
                        "Payment record not found"
                    )

                payment, order = record

                if payment.status != "failed":

                    return {
                        "payment_id": payment_id,
                        "status": "skipped",
                        "reason": "payment_not_failed",
                    }

                context = build_payment_context(
                    payment,
                    order,
                )

                feature_data = (
                    await feature_service_v2
                    .prepare_features(
                        session,
                        payment_id=payment_id,
                    )
                )

                payment_context = {
                    "payment_id": context.payment_id,
                    "amount": context.amount,
                    "currency": context.currency,
                    "method": context.payment_method,
                    "status": context.payment_status,
                    "bank": context.bank,
                    "error_code": context.error_code,
                    "error_source": context.error_source,
                    "error_step": context.error_step,
                    "error_reason": context.error_reason,
                    "order_status": context.order_status,
                    "order_amount_due": context.order_amount_due,
                }

                diagnosis_task = (
                    await outbox_service
                    .enqueue_payment_diagnosis(
                        session,
                        payment_id=payment_id,
                    )
                )

                diagnosis_task_id = str(
                    diagnosis_task.id
                )

                diagnosis_status = (
                    "diagnosis_enqueued"
                )

            logger.info(
                "Payment features prepared: "
                "payment_id=%s diagnosis_task_id=%s",
                payment_id,
                diagnosis_task_id,
            )

            return {
                "payment_id": payment_id,
                "status": "prepared",
                "payment_context": payment_context,
                "feature_data": feature_data,
                "diagnosis_status": diagnosis_status,
                "diagnosis_task_id": diagnosis_task_id,
                "recovery_blocked": True,
                "recovery_block_reasons": feature_data[
                    "recovery_block_reasons"
                ],
            }


task_service = TaskService()