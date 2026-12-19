"""Extract database payment features for Model V2."""

import pandas as pd

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.payment import Payment

from app.features.feature_contract_v2 import (
    REQUIRED_EVENT_COLUMNS,
    RAW_FEATURES_V2,
)

from app.features.feature_engineering_v2 import (
    build_features_v2,
)

def payment_to_event(payment: Payment) -> dict:

    if payment.currency != "INR":
        raise ValueError("Model V2 supports INR only")

    if payment.amount <= 0:
        raise ValueError("Invalid payment amount")

    if payment.razorpay_created_at.utcoffset() is None:
        raise ValueError("Timezone-aware timestamp required")

    return {
        "payment_id": payment.razorpay_payment_id,

        "merchant_id": None,
        "customer_id": None,

        "bank_id": payment.bank,

        "payment_method": payment.method,

        "amount": payment.amount / 100.0,

        "currency": payment.currency,

        "timestamp": payment.razorpay_created_at,

        "status": payment.status,

        "error_source": payment.error_source,

        "error_step": payment.error_step,

        "error_reason": payment.error_reason,
    }

from app.features.payrevive_test_history import load as _test_history_v2

async def extract_database_features_v2(
    session: AsyncSession,
    *,
    payment_id: str,
) -> dict:

    statement = select(Payment).where(
        Payment.razorpay_payment_id == payment_id
    )

    result = await session.execute(statement)

    payment = result.scalar_one_or_none()

    if payment is None:
        raise LookupError("Payment not found")

    if payment.status != "failed":
        raise ValueError("Payment must have failed status")

    target = payment_to_event(payment)
    candidate = target.copy()
    import logging
    try:
        async with session.begin_nested():
            events = await _test_history_v2(session, candidate)
        target = candidate
    except Exception as exc:
        logging.getLogger(__name__).warning("Test history unavailable (%s)", type(exc).__name__)
        events = []
    targets = pd.DataFrame([target], columns=REQUIRED_EVENT_COLUMNS)
    history = pd.DataFrame(events, columns=REQUIRED_EVENT_COLUMNS)
    features = build_features_v2(
        events=history,
        targets=targets,
    )

    row = features.iloc[0]

    output = {}

    for name in RAW_FEATURES_V2:

        value = row[name]

        if pd.isna(value):

            output[name] = None

        elif hasattr(value, "item"):

            output[name] = value.item()

        else:

            output[name] = value

    return output