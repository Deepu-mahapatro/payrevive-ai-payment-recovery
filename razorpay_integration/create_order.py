"""
Creates a Razorpay order for a customer payment
and returns the order details.
"""

import json
from uuid import uuid4

from razorpay_integration.client import client


def create_order(amount_paise: int, currency: str = "INR"):

    # Validate the payment amount
    if amount_paise <= 0:
        raise ValueError("Amount must be greater than zero.")

    # Prepare order details
    order_data = {
        "amount": amount_paise,
        "currency": currency,
        "receipt": f"receipt_{uuid4().hex}"
    }

    # Send order creation request to Razorpay
    order = client.order.create(data=order_data)

    return order


if __name__ == "__main__":
    try:
        # Create a test order for Rs. 500
        order = create_order(amount_paise=50000)

        print("Order created successfully.")
        print(json.dumps(order, indent=4))

    except Exception as error:
        print(f"Order creation failed: {error}")
        raise SystemExit(1)