import os

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from razorpay_integration.client import client
from app.db.session import AsyncSessionLocal
from app.repositories.verified_test_recovery_repository import (
    VerifiedTestRecoveryRepository,
)
from app.services.razorpay_service import (
    get_order_payments_async,
    verify_payment_async,
)
from app.schemas.payment import PaymentVerifyRequest


def require_test_mode():
    auth = getattr(client, "auth", None)

    if (
        not auth
        or not str(auth[0]).startswith("rzp_test_")
        or auth[0] != os.getenv("RAZORPAY_KEY_ID")
    ):
        raise HTTPException(403, "Test Mode required")


async def authorize_recovery(payment_id, uid):
    require_test_mode()

    payment = await run_in_threadpool(
        client.payment.fetch, payment_id
    )

    order_id = payment.get("order_id")

    if not order_id or payment.get("id") != payment_id:
        raise HTTPException(409, "Invalid original payment")

    order = await run_in_threadpool(
        client.order.fetch, order_id
    )

    if (
        payment.get("status") != "failed"
        or order.get("id") != order_id
        or order.get("status") not in ("created", "attempted")
        or order.get("currency") != "INR"
        or payment.get("currency") != "INR"
        or order.get("amount_due", 0) <= 0
        or order.get("amount_paid") != 0
        or order.get("amount_due") != order.get("amount")
        or payment.get("amount") != order.get("amount")
    ):
        raise HTTPException(
            409, "Order is not eligible for test recovery"
        )

    async with AsyncSessionLocal() as session:
        await get_order_payments_async(session, order_id)

    async with AsyncSessionLocal() as session:
        repo = VerifiedTestRecoveryRepository(session)

        from sqlalchemy import text
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:order_id))"),dict(order_id=order_id))
        automatic = await session.scalar(text("""
          SELECT 1 FROM automatic_test_recoveries a
          WHERE a.razorpay_order_id=:oid AND a.environment='TEST'
            AND a.status IN ('PENDING','PROCESSING','AWAITING_CUSTOMER','VERIFIED')
            AND NOT EXISTS (SELECT 1 FROM verified_test_recoveries v
              WHERE v.razorpay_order_id=:oid AND v.authorized_by=:uid AND v.original_payment_id=:pid)
        """),dict(oid=order_id,uid=uid,pid=payment_id))
        if automatic:
            raise HTTPException(409,"Automatic Test case already reserved this order")
        try:
            row = await repo.authorize(
                payment_id,
                order_id,
                order["amount_due"],
                uid,
            )
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None

        if (
            row["status"] != "AUTHORIZED"
            or row["razorpay_order_id"] != order_id
            or row["outstanding_amount_paise"]
                != order["amount_due"]
        ):
            raise HTTPException(409, "Recovery unavailable")

        await session.commit()

    return {
        "key": client.auth[0],
        "order_id": order_id,
        "amount": order["amount_due"],
        "currency": "INR",
        "original_payment_id": payment_id,
        "environment": "TEST",
    }


async def verify_recovery(payment_id, uid, data):
    require_test_mode()

    async with AsyncSessionLocal() as session:
        repo = VerifiedTestRecoveryRepository(session)
        row = await repo.get(payment_id, uid)

    if not row:
        raise HTTPException(404, "Recovery not authorized")

    if row["status"] == "VERIFIED":
        if (
            data.get("razorpay_payment_id")
            != row["repayment_payment_id"]
        ):
            raise HTTPException(409, "Recovery already verified")

        return row

    if row["status"] != "AUTHORIZED":
        raise HTTPException(409, "Recovery unavailable")

    order_id = row["razorpay_order_id"]

    try:
        body = PaymentVerifyRequest.model_validate(data)
    except ValueError:
        raise HTTPException(422, "Invalid checkout response")

    repayment_id = body.razorpay_payment_id

    if (
        body.razorpay_order_id != order_id
        or repayment_id == payment_id
    ):
        raise HTTPException(409, "Payment attribution mismatch")

    async with AsyncSessionLocal() as session:
        await verify_payment_async(session, body, order_id)

    original = await run_in_threadpool(
        client.payment.fetch, payment_id
    )

    repayment = await run_in_threadpool(
        client.payment.fetch, repayment_id
    )

    order = await run_in_threadpool(
        client.order.fetch, order_id
    )

    expected = row["outstanding_amount_paise"]

    if (
        original.get("id") != payment_id
        or original.get("status") != "failed"
        or original.get("order_id") != order_id
        or repayment.get("id") != repayment_id
        or repayment.get("order_id") != order_id
        or repayment.get("status") != "captured"
        or repayment.get("captured") is not True
        or repayment.get("amount") != expected
        or repayment.get("currency") != "INR"
        or repayment.get("amount_refunded", 0) != 0
        or repayment.get("created_at", 0)
            <= row["authorized_at"].timestamp()
        or order.get("id") != order_id
        or order.get("currency") != "INR"
        or order.get("status") != "paid"
        or order.get("amount_due") != 0
        or order.get("amount_paid") != expected
    ):
        raise HTTPException(
            409,
            "Capture or recovery attribution not verified"
        )

    async with AsyncSessionLocal() as session:
        await get_order_payments_async(session, order_id)

    evidence = {
        "environment": "TEST",
        "verification_method": "RAZORPAY_SIGNATURE_AND_FETCH",
        "original_payment_id": payment_id,
        "repayment_payment_id": repayment_id,
        "order_id": order_id,
        "captured": True,
        "amount_paise": expected,
        "currency": "INR",
        "order_status": "paid",
        "amount_due": 0,
        "learning_allowed": False,
    }

    async with AsyncSessionLocal() as session:
        repo = VerifiedTestRecoveryRepository(session)

        result = await repo.mark_verified(
            payment_id, uid, repayment_id, evidence
        )

        if (
            not result
            or result["status"] != "VERIFIED"
            or result["repayment_payment_id"] != repayment_id
        ):
            raise HTTPException(409, "Recovery state changed")

        await session.commit()

    return result


async def recovery_summary(uid):
    require_test_mode()

    async with AsyncSessionLocal() as session:
        repo = VerifiedTestRecoveryRepository(session)
        return await repo.summary(uid)
