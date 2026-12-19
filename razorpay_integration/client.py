"""
Connects our application to Razorpay and verifies
the API credentials by fetching payment records.
"""

import os

import razorpay
from dotenv import load_dotenv

# Load credentials from the .env file
load_dotenv()

key_id = os.getenv("RAZORPAY_KEY_ID")
key_secret = os.getenv("RAZORPAY_KEY_SECRET")

# Validate credentials
if not key_id or not key_secret:
    raise ValueError("Razorpay API credentials are missing.")

# Ensure we are using Test Mode
if not key_id.startswith("rzp_test_"):
    raise ValueError("Please use Razorpay Test Mode credentials.")

# Initialize the Razorpay client
client = razorpay.Client(auth=(key_id, key_secret))

# Verify the connection
if __name__ == "__main__":
    try:
        client.payment.all({"count": 1})

        print("Razorpay connection successful.")
        print("Mode: TEST")
        print("API credentials verified successfully.")

    except Exception as error:
        print(f"Razorpay connection failed: {error}")
        raise SystemExit(1)