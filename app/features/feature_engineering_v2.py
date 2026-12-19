"""Shared feature engineering for diagnosis Model V2."""

import numpy as np
import pandas as pd

from app.features.feature_contract_v2 import (
    CATEGORICAL_FEATURES,
    MISSING_CATEGORY,
    RAW_FEATURES_V2,
    REQUIRED_EVENT_COLUMNS,
    TIMEZONE,
)

TERMINAL_STATUSES = {"captured", "failed"}


def normalize_events(frame: pd.DataFrame) -> pd.DataFrame:

    missing = [
        c for c in REQUIRED_EVENT_COLUMNS
        if c not in frame.columns
    ]

    if missing:
        raise ValueError(f"Missing event columns: {missing}")

    result = frame.copy().reset_index(drop=True)

    text_columns = [
        "payment_id",
        "merchant_id",
        "customer_id",
        "bank_id",
        "currency",
        "status",
        *CATEGORICAL_FEATURES,
    ]

    for column in text_columns:
        result[column] = (
            result[column]
            .astype("string")
            .str.strip()
            .replace("", pd.NA)
        )

    for column in ["status", *CATEGORICAL_FEATURES]:
        result[column] = result[column].str.lower()

    result["currency"] = result["currency"].str.upper()

    if not result["currency"].eq("INR").fillna(False).all():
        raise ValueError("Model V2 supports INR only")

    result["timestamp"] = pd.to_datetime(
        result["timestamp"],
        errors="raise",
        utc=True,
    )

    if result["timestamp"].isna().any():
        raise ValueError("Missing timestamps")

    result["amount"] = pd.to_numeric(
        result["amount"],
        errors="raise",
    )

    amounts = result["amount"].to_numpy(dtype=float)

    if not np.isfinite(amounts).all() or (amounts <= 0).any():
        raise ValueError("Invalid payment amounts")

    if result["payment_id"].isna().any():
        raise ValueError("Missing payment identifiers")

    if result["payment_id"].duplicated().any():
        raise ValueError("Duplicate payment identifiers")

    return result


def calculate_history(
    history,
    targets,
    group_columns,
    window,
):

    size = len(targets)

    counts = np.zeros(size, dtype=np.int64)
    failures = np.full(size, np.nan)
    success_rates = np.full(size, np.nan)

    history = history.dropna(subset=group_columns)
    valid_targets = targets.dropna(subset=group_columns)

    history_groups = {
        key: group
        for key, group in history.groupby(
            group_columns,
            sort=False,
        )
    }

    window_ns = pd.Timedelta(window).value

    for key, target_group in valid_targets.groupby(
        group_columns,
        sort=False,
    ):

        previous = history_groups.get(key)

        if previous is None:
            continue

        previous = previous.sort_values("timestamp")

        previous_times = (
            previous["timestamp"]
            .dt.as_unit("ns")
            .astype("int64")
            .to_numpy()
        )

        target_times = (
            target_group["timestamp"]
            .dt.as_unit("ns")
            .astype("int64")
            .to_numpy()
        )

        captured = (
            previous["status"]
            .eq("captured")
            .to_numpy(dtype=np.int64)
        )

        cumulative = np.concatenate(
            ([0], np.cumsum(captured))
        )

        left = np.searchsorted(
            previous_times,
            target_times - window_ns,
            side="left",
        )

        right = np.searchsorted(
            previous_times,
            target_times,
            side="left",
        )

        total = right - left

        successes = (
            cumulative[right] - cumulative[left]
        )

        failed = total - successes

        positions = target_group.index.to_numpy()

        counts[positions] = total

        available = total > 0
        valid_positions = positions[available]

        failures[valid_positions] = failed[available]

        success_rates[valid_positions] = (
            successes[available] / total[available]
        )

    return counts, failures, success_rates


def build_features_v2(
    events: pd.DataFrame,
    targets: pd.DataFrame | None = None,
) -> pd.DataFrame:

    history = normalize_events(events)

    if targets is None:
        targets = history.loc[
            history["status"].eq("failed")
        ].copy()
    else:
        targets = normalize_events(targets)

    targets = targets.reset_index(drop=True)

    if not targets["status"].eq("failed").fillna(False).all():
        raise ValueError("Targets must be failed payments")

    history = history.loc[
        history["status"].isin(TERMINAL_STATUSES)
    ].copy()

    features = pd.DataFrame(index=targets.index)

    for column in CATEGORICAL_FEATURES:
        features[column] = (
            targets[column]
            .fillna(MISSING_CATEGORY)
            .astype(str)
        )

    features["amount_rupees"] = (
        targets["amount"].astype(float)
    )

    local_time = targets["timestamp"].dt.tz_convert(TIMEZONE)

    features["hour_of_day"] = local_time.dt.hour

    features["day_of_week"] = local_time.dt.dayofweek

    features["is_month_end"] = (
        local_time.dt.is_month_end.astype(int)
    )

    scope = ["merchant_id", "currency"]

    bank_count, bank_failures, bank_rate = calculate_history(
        history, targets, scope + ["bank_id"], "1h"
    )

    method_count, _, method_rate = calculate_history(
        history, targets, scope + ["payment_method"], "1h"
    )

    customer_count_30d, _, customer_rate = calculate_history(
        history, targets, scope + ["customer_id"], "30d"
    )

    customer_count_7d, customer_failures, _ = calculate_history(
        history, targets, scope + ["customer_id"], "7d"
    )

    features["bank_success_rate_1h"] = bank_rate

    features["bank_failure_count_1h"] = bank_failures

    features["method_success_rate_1h"] = method_rate

    features["customer_success_rate_30d"] = customer_rate

    features["customer_failure_count_7d"] = customer_failures

    features["bank_history_count_1h"] = bank_count

    features["method_history_count_1h"] = method_count

    features["customer_history_count_30d"] = customer_count_30d

    features["customer_history_count_7d"] = customer_count_7d

    features["bank_history_available"] = (
        bank_count > 0
    ).astype(int)

    features["method_history_available"] = (
        method_count > 0
    ).astype(int)

    features["customer_history_available_30d"] = (
        customer_count_30d > 0
    ).astype(int)

    features["customer_history_available_7d"] = (
        customer_count_7d > 0
    ).astype(int)

    return features[RAW_FEATURES_V2].copy()
