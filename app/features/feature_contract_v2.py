"""Versioned feature contract for payment diagnosis V2."""

import json
from pathlib import Path

FEATURE_VERSION = "2.0.0"
TIMEZONE = "Asia/Kolkata"
TARGET_COLUMN = "true_cause"
MISSING_CATEGORY = "__missing__"

CATEGORICAL_FEATURES = [
    "error_source",
    "error_step",
    "error_reason",
    "payment_method",
]

NUMERIC_FEATURES = [
    "amount_rupees",
    "hour_of_day",
    "day_of_week",
    "is_month_end",
    "bank_success_rate_1h",
    "bank_failure_count_1h",
    "method_success_rate_1h",
    "customer_success_rate_30d",
    "customer_failure_count_7d",
    "bank_history_count_1h",
    "method_history_count_1h",
    "customer_history_count_30d",
    "customer_history_count_7d",
    "bank_history_available",
    "method_history_available",
    "customer_history_available_30d",
    "customer_history_available_7d",
]

RAW_FEATURES_V2 = CATEGORICAL_FEATURES + NUMERIC_FEATURES

FAILURE_CLASSES = [
    "AUTH_TIMEOUT",
    "BANK_DOWNTIME",
    "INSUFFICIENT_FUNDS",
    "MERCHANT_ERROR",
    "NETWORK_TRANSIENT",
    "PERMANENT_DECLINE",
    "WRONG_CREDENTIALS",
]

REQUIRED_EVENT_COLUMNS = [
    "payment_id",
    "merchant_id",
    "customer_id",
    "bank_id",
    "payment_method",
    "amount",
    "currency",
    "timestamp",
    "status",
    "error_source",
    "error_step",
    "error_reason",
]

HISTORY_WINDOWS = {
    "bank": "1h",
    "method": "1h",
    "customer_success": "30d",
    "customer_failure": "7d",
}


def get_feature_contract() -> dict:
    return {
        "feature_version": FEATURE_VERSION,
        "timezone": TIMEZONE,
        "currency": "INR",
        "amount_unit": "rupees",
        "target_column": TARGET_COLUMN,
        "raw_features": RAW_FEATURES_V2,
        "categorical_features": CATEGORICAL_FEATURES,
        "numeric_features": NUMERIC_FEATURES,
        "feature_count": len(RAW_FEATURES_V2),
        "failure_classes": FAILURE_CLASSES,
        "history_windows": HISTORY_WINDOWS,
        "history_scope": ["merchant_id", "currency"],
        "history_policy": {
            "strictly_before_payment_timestamp": True,
            "terminal_statuses": ["captured", "failed"],
            "missing_history_value": None,
            "missing_history_indicators": True,
            "exclude_current_payment": True,
            "missing_identity": "history_unavailable",
        },
        "categorical_policy": {
            "preserve_gateway_categories": True,
            "missing_category": MISSING_CATEGORY,
        },
        "excluded_features": {
            "is_maintenance_window": "No reliable maintenance source",
            "amount_bucket": "Replaced with numeric payment amount",
        },
        "automatic_recovery_approved": False,
    }


def save_feature_contract(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(get_feature_contract(), indent=4),
        encoding="utf-8",
    )
