"""Merge verified Test Mode recovery evidence into dashboard records."""

from sqlalchemy import text
from .summary import RECEIPTS
from .case_status import explain
from app.db.session import AsyncSessionLocal


async def enrich_test_records(records, uid):

    async with AsyncSessionLocal() as session:

        result = await session.execute(
            text(RECEIPTS + """
                SELECT *
                FROM receipts
                WHERE workspace_id = :workspace
                  AND environment = 'TEST'
                  AND status = 'VERIFIED'
                  AND outcome_verified = TRUE
                  AND attribution_verified = TRUE
            """),
            {"workspace": uid},
        )

        recoveries = {
            row["original_payment_id"]: dict(row)
            for row in result.mappings()
        }

        cases = await session.execute(text("""
            SELECT original_payment_id, razorpay_order_id, selected_action, status,
                   predicted_cause, confidence FROM automatic_test_recoveries
            WHERE workspace_id=:workspace AND environment='TEST'
        """), {"workspace": uid})
        automatic = {(r["original_payment_id"],r["razorpay_order_id"]): dict(r)
                     for r in cases.mappings()}

    for record in records:
        case = automatic.get((record.get("payment_id"),record.get("order_id")))
        if case and record.get("status")=="failed":
            record["automatic_case"] = {**case, "reason": explain(case)}


        recovery = recoveries.get(
            record.get("payment_id")
        )

        if recovery is None:
            continue

        if record.get("order_id") != recovery["razorpay_order_id"] or record.get("status") != "failed":
            continue
        record["verified_paise"] = int(
            recovery["recovered_amount_paise"]
        )

        record["verified_test_recovery"] = {
            "status": "VERIFIED",
            "environment": "TEST",
            "recovered_amount_paise": int(
                recovery["recovered_amount_paise"]
            ),
            "remaining_amount_paise": 0,
            "repayment_payment_id":
                recovery["repayment_payment_id"],
            "outcome_verified": True,
            "attribution_verified": True,
            "recovery_source": recovery["recovery_source"],
            "automatic_action": recovery["automatic_action"],
            "reward": recovery["reward"],
            "posterior_updated": recovery["posterior_updated"],
            "verified_at": recovery["verified_at"].isoformat(),
            "real_revenue_paise": 0,
        }

    return records
