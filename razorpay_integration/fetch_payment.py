"""
Fetches complete payment transaction details from
Razorpay using a unique payment ID.
"""

import json
import argparse

from razorpay_integration.client import client


def fetch_payment(payment_id: str):

    # Validate the payment ID
    if not payment_id.startswith("pay_"):
        raise ValueError("Invalid Razorpay payment ID.")

    # Retrieve payment details from Razorpay
    payment = client.payment.fetch(payment_id)

    return payment


if __name__ == "__main__":

    parser = argparse.ArgumentParser(
        description="Fetch Razorpay payment details."
    )

    parser.add_argument("payment_id")
    args = parser.parse_args()

    try:
        payment = fetch_payment(args.payment_id)

        print("Payment fetched successfully.")
        print(json.dumps(payment, indent=4))

    except Exception as error:
        print(f"Payment fetching failed: {error}")
        raise SystemExit(1)