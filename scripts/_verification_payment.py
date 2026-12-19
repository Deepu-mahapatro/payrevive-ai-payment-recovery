"""Local default for standalone payment verification scripts."""
import os
from pathlib import Path

from dotenv import dotenv_values


def verification_payment_id() -> str:
    name = "PAYREVIVE_VERIFICATION_PAYMENT_ID"
    value = os.getenv(name)
    if value is None:
        value = dotenv_values(Path(__file__).resolve().parents[1] / ".env", interpolate=False).get(name)
    return (value or "").strip() or "pay_Example0000001"
