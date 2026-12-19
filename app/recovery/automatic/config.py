"""Automatic recovery runtime configuration."""

import os


def automatic_test_enabled() -> bool:
    return (
        os.getenv(
            "AUTOMATIC_TEST_RECOVERY_ENABLED", "false"
        ).strip().lower() == "true"
        and os.getenv(
            "RAZORPAY_KEY_ID", ""
        ).startswith("rzp_test_")
    )


def require_automatic_test_mode():
    if not automatic_test_enabled():
        raise RuntimeError(
            "Automatic Test Mode recovery is disabled"
        )


MAX_ATTEMPTS = 1
MAX_AMOUNT_PAISE = 1_000_000
MIN_CONFIDENCE = 0.80
DEFAULT_DELAY_SECONDS = 300
