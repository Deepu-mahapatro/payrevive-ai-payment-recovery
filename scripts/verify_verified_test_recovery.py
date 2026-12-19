"""Read-only verification of manually authorized test recoveries."""

import argparse
import asyncio

from sqlalchemy import text
from app.db.session import AsyncSessionLocal
from razorpay_integration.client import client


def check(label, condition):
    print(f"{label:<42} : {'PASSED' if condition else 'FAILED'}")

    if not condition:
        raise AssertionError(label)


async def main(payment_id):

    print("\n===== VERIFIED TEST RECOVERY =====\n")

    check(
        "Razorpay Test Mode",
        str(client.auth[0]).startswith("rzp_test_")
    )

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                SELECT *
                FROM verified_test_recoveries
                WHERE original_payment_id = :payment_id
            """),
            {"payment_id": payment_id}
        )

        row = result.mappings().one_or_none()

    check("Recovery record exists", row is not None)

    check("Recovery status", row["status"] == "VERIFIED")
    check("Test environment", row["environment"] == "TEST")
    check("Outcome verified", row["outcome_verified"] is True)
    check("Attribution verified", row["attribution_verified"] is True)

    check(
        "Recovered amount matches authorization",
        row["recovered_amount_paise"]
        == row["outstanding_amount_paise"] > 0
    )

    repayment_id = row["repayment_payment_id"]
    order_id = row["razorpay_order_id"]

    original = client.payment.fetch(payment_id)
    repayment = client.payment.fetch(repayment_id)
    order = client.order.fetch(order_id)

    check("Original payment failed", original["status"] == "failed")

    check("Distinct repayment ID", repayment_id != payment_id)

    check(
        "Original payment order matches",
        original["order_id"] == order_id
    )

    check(
        "Repayment order matches",
        repayment["order_id"] == order_id
    )

    check("Repayment captured", repayment["status"] == "captured")
    check("Capture confirmed", repayment["captured"] is True)

    check(
        "Repayment amount verified",
        repayment["amount"] == row["recovered_amount_paise"]
    )

    check("Currency verified", repayment["currency"] == "INR")
    check("No refund recorded", repayment["amount_refunded"] == 0)
    check("Order fully paid", order["status"] == "paid")
    check("Outstanding balance zero", order["amount_due"] == 0)

    check(
        "Order paid amount verified",
        order["amount_paid"] == row["recovered_amount_paise"]
    )

    evidence = row["verification_evidence"] or {}

    check(
        "Production learning disabled in evidence",
        evidence.get("learning_allowed") is False
    )

    print("\n===== FINAL RECOVERY RESULT =====\n")

    print("Original payment :", payment_id)
    print("Repayment ID     :", repayment_id)
    print("Order ID         :", order_id)
    print("Environment      : TEST")
    print("Recovery status  :", row["status"])
    print(
        "Recovered amount : INR",
        f'{row["recovered_amount_paise"] / 100:,.2f}'
    )
    print("Outstanding      : INR 0.00")
    print("Real revenue     : INR 0.00")
    print("\nFINAL VERIFICATION: PASSED")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--payment-id",
        required=True
    )

    args = parser.parse_args()

    asyncio.run(main(args.payment_id))
