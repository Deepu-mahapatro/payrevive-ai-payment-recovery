"""
Verifies the Razorpay payment signature and checks
the actual payment status using the Payments API.
"""

import argparse

from razorpay.errors import SignatureVerificationError
from razorpay_integration.client import client
from razorpay_integration.fetch_payment import fetch_payment


from app.core.exceptions import PaymentMismatchError

def verify_payment(order_id: str, payment_id: str, signature: str):

    # Prepare the signature verification parameters
    payment_data = {
        "razorpay_order_id": order_id,
        "razorpay_payment_id": payment_id,
        "razorpay_signature": signature
    }

    # Verify the signature using the Razorpay SDK
    client.utility.verify_payment_signature(payment_data)

    # Fetch the actual payment record
    payment = fetch_payment(payment_id)

    # Verify that the payment belongs to our order
    if payment["order_id"] != order_id:
        raise PaymentMismatchError()

    return payment


if __name__ == "__main__":

    parser = argparse.ArgumentParser(
        description="Verify Razorpay payment."
    )

    parser.add_argument("order_id")
    parser.add_argument("payment_id")
    parser.add_argument("signature")

    args = parser.parse_args()

    try:
        payment = verify_payment(
            args.order_id,
            args.payment_id,
            args.signature
        )

        print("Payment signature verified successfully.")
        print("Payment ID:", payment["id"])
        print("Order ID:", payment["order_id"])
        print("Amount:", payment["amount"] / 100, "INR")
        print("Payment status:", payment["status"])
        print("Captured:", payment["captured"])

        if payment["status"] == "captured":
            print("Payment verification completed successfully.")
        else:
            print("Payment is not yet captured.")

    except SignatureVerificationError:
        print("Payment verification failed: Invalid signature.")
        raise SystemExit(1)

    except Exception as error:
        print(f"Payment verification failed: {error}")
        raise SystemExit(1)