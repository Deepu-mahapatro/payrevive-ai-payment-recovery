"""Authorized Test Mode recovery orchestration."""

from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from app.db.session import AsyncSessionLocal
from razorpay_integration.client import client

from app.recovery.automatic.config import (
    require_automatic_test_mode,
)

from app.recovery.automatic.policy import RecoveryContext
from app.recovery.automatic.decision import decide

from app.recovery.automatic.repository import (
    AutomaticRecoveryRepository,
)

from app.services.verified_test_recovery_service import (
    require_test_mode,
)


async def prepare_recovery(
    *,
    payment_id,
    workspace_id,
    authorized_order_id,
):

    require_automatic_test_mode()
    require_test_mode()

    from app.features.payrevive_test_history import scope, owned_orders
    sc = scope()
    if not sc or sc[0] != workspace_id or authorized_order_id not in owned_orders(sc):
        raise ValueError("Linked Test workspace ownership required")

    payment = await run_in_threadpool(
        client.payment.fetch,
        payment_id,
    )

    if payment.get("id") != payment_id or payment.get("order_id") != authorized_order_id:
        raise ValueError("Order ownership mismatch")

    order = await run_in_threadpool(
        client.order.fetch,
        authorized_order_id,
    )

    if order.get("id") != authorized_order_id or order.get("amount") != payment.get("amount"):
        raise ValueError("Order evidence mismatch")

    if payment.get("status") != "failed":
        return {"status": "SKIPPED_NOT_FAILED"}

    if order.get("status") == "paid":
        return {"status": "SKIPPED_ALREADY_PAID"}

    if (
        order.get("currency") != "INR"
        or payment.get("currency") != "INR"
        or order.get("amount_paid") != 0
        or order.get("amount_due") != payment.get("amount")
    ):
        return {"status": "MANUAL_REVIEW"}

    async with AsyncSessionLocal() as session:

        async with session.begin():

            await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:oid))"),
                                  {"oid": authorized_order_id})
            repo = AutomaticRecoveryRepository(session)

            existing = await repo.get(
                payment_id,
                workspace_id,
            )

            if existing:
                return existing

            result = await session.execute(
                text("""
                    SELECT
                        pr.predicted_cause,
                        pr.confidence,
                        pr.model_version
                    FROM predictions pr
                    JOIN payments p
                      ON p.id = pr.payment_id
                    WHERE p.razorpay_payment_id = :payment
                    ORDER BY pr.created_at DESC
                    LIMIT 1
                """),
                {"payment": payment_id},
            )

            prediction = result.mappings().first()

            if not prediction:
                return {"status": "AWAITING_DIAGNOSIS"}

            if prediction["model_version"] != "2.0.0":
                return {"status": "MANUAL_REVIEW"}

            if (
                prediction["confidence"] is None
                or not prediction["predicted_cause"]
            ):
                return {"status": "MANUAL_REVIEW"}

            manual = await session.execute(
                text("""
                    SELECT 1
                    FROM verified_test_recoveries
                    WHERE original_payment_id = :payment
                       OR razorpay_order_id = :order
                """),
                {
                    "payment": payment_id,
                    "order": authorized_order_id,
                },
            )

            if manual.first():
                return {
                    "status": "EXISTING_RECOVERY"
                }

            context = RecoveryContext(
                environment="TEST",
                payment_status=payment["status"],
                order_status=order["status"],
                currency=order["currency"],
                outstanding_amount_paise=int(
                    order["amount_due"]
                ),
                predicted_cause=prediction["predicted_cause"],
                confidence=float(
                    prediction["confidence"]
                ),
                workspace_authorized=True,
                automatic_test_enabled=True,
                attempt_count=0,
            )

            decision = await decide(
                session,
                context,
                workspace_id,
                payment.get("method", "unknown"),
            )

            return await repo.create(
                payment_id=payment_id,
                order_id=authorized_order_id,
                workspace_id=workspace_id,
                context=context,
                decision=decision,
            )
