"""Prepare chronological datasets for diagnosis Model V2."""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from app.features.feature_contract_v2 import (
    CATEGORICAL_FEATURES,
    NUMERIC_FEATURES,
    FAILURE_CLASSES,
    FEATURE_VERSION,
    RAW_FEATURES_V2,
    TARGET_COLUMN,
    save_feature_contract,
)

from app.features.feature_engineering_v2 import (
    build_features_v2,
    normalize_events,
)

ROOT = Path(__file__).resolve().parents[1]

RAW_PATH = ROOT / "data/raw/payment_transactions.csv"

OUTPUT_DIR = ROOT / "data/v2"

CONTRACT_PATH = ROOT / "artifacts/v2/feature_contract.json"

REPORT_PATH = ROOT / "reports/diagnosis/dataset_v2_report.json"

def validate_features(features):

    if list(features.columns) != RAW_FEATURES_V2:
        raise ValueError("Feature ordering mismatch")

    mandatory = [
        *CATEGORICAL_FEATURES,
        "amount_rupees",
        "hour_of_day",
        "day_of_week",
        "is_month_end",
    ]

    if features[mandatory].isna().any().any():
        raise ValueError("Missing mandatory features")

    if not features["hour_of_day"].between(0, 23).all():
        raise ValueError("Invalid hour")

    if not features["day_of_week"].between(0, 6).all():
        raise ValueError("Invalid weekday")

    for column in [
        "bank_success_rate_1h",
        "method_success_rate_1h",
        "customer_success_rate_30d",
    ]:
        if not features[column].dropna().between(0, 1).all():
            raise ValueError(f"Invalid rate: {column}")

    for column in NUMERIC_FEATURES:
        if not np.isfinite(features[column].dropna()).all():
            raise ValueError(f"Invalid numeric feature: {column}")

    history_checks = [
        (
            "bank_history_count_1h",
            "bank_history_available",
            [
                "bank_success_rate_1h",
                "bank_failure_count_1h",
            ],
        ),
        (
            "method_history_count_1h",
            "method_history_available",
            ["method_success_rate_1h"],
        ),
        (
            "customer_history_count_30d",
            "customer_history_available_30d",
            ["customer_success_rate_30d"],
        ),
        (
            "customer_history_count_7d",
            "customer_history_available_7d",
            ["customer_failure_count_7d"],
        ),
    ]

    for count, available, metrics in history_checks:

        expected = (features[count] > 0).astype(int)

        if not expected.eq(features[available]).all():
            raise ValueError(f"Invalid indicator: {available}")

        for metric in metrics:
            if not features[metric].isna().eq(
                features[count].eq(0)
            ).all():
                raise ValueError(f"Invalid history: {metric}")

def verify_temporal_isolation(events, targets, features):

    positions = np.linspace(
        0,
        len(targets) - 1,
        num=min(10, len(targets)),
        dtype=int,
    )

    for position in positions:

        target = targets.iloc[[position]].copy()

        cutoff = target["timestamp"].iloc[0]

        previous = events.loc[
            events["timestamp"] < cutoff
        ].copy()

        isolated = build_features_v2(previous, target)

        expected = features.iloc[
            [position]
        ].reset_index(drop=True)

        pd.testing.assert_frame_equal(
            expected,
            isolated,
            check_dtype=False,
        )

def chronological_split(dataset):

    timestamps = dataset["timestamp"]

    total = len(dataset)

    train_end = timestamps.iloc[int(total * 0.60)]
    validation_end = timestamps.iloc[int(total * 0.75)]
    calibration_end = timestamps.iloc[int(total * 0.85)]

    return {
        "train": dataset.loc[
            timestamps < train_end
        ].copy(),

        "validation": dataset.loc[
            (timestamps >= train_end)
            & (timestamps < validation_end)
        ].copy(),

        "calibration": dataset.loc[
            (timestamps >= validation_end)
            & (timestamps < calibration_end)
        ].copy(),

        "test": dataset.loc[
            timestamps >= calibration_end
        ].copy(),
    }

def main():

    print("=" * 70)
    print("PAYREVIVE - MODEL V2 DATASET PREPARATION")
    print("=" * 70)

    raw = pd.read_csv(RAW_PATH)

    events = normalize_events(raw)

    events = events.sort_values(
        ["timestamp", "payment_id"]
    ).reset_index(drop=True)

    failed = events.loc[
        events["status"].eq("failed")
    ].copy().reset_index(drop=True)

    if failed.empty:
        raise ValueError("No failed payments")

    if failed[TARGET_COLUMN].isna().any():
        raise ValueError("Missing failure labels")

    failed[TARGET_COLUMN] = (
        failed[TARGET_COLUMN]
        .astype(str)
        .str.strip()
        .str.upper()
    )

    if set(failed[TARGET_COLUMN].unique()) != set(FAILURE_CLASSES):
        raise ValueError("Failure class mismatch")

    print("Raw transactions:", len(events))

    print(
        "Captured transactions:",
        int(events["status"].eq("captured").sum()),
    )

    print("Failed transactions:", len(failed))

    print("\nGenerating Model V2 features...")

    features = build_features_v2(events, failed)

    validate_features(features)

    verify_temporal_isolation(events, failed, features)

    print("Feature validation: PASSED")
    print("Temporal isolation checks: PASSED")

    dataset = features.copy()

    dataset["payment_id"] = failed["payment_id"].to_numpy()

    dataset["timestamp"] = failed["timestamp"].to_numpy()

    dataset[TARGET_COLUMN] = failed[TARGET_COLUMN].to_numpy()

    dataset = dataset.sort_values(
        ["timestamp", "payment_id"]
    ).reset_index(drop=True)

    splits = chronological_split(dataset)

    previous_end = None

    for name, split in splits.items():

        if split.empty:
            raise ValueError(f"Empty split: {name}")

        start = split["timestamp"].min()
        end = split["timestamp"].max()

        if previous_end is not None and start <= previous_end:
            raise ValueError("Chronological overlap")

        previous_end = end

        missing_classes = (
            set(FAILURE_CLASSES)
            - set(split[TARGET_COLUMN].unique())
        )

        if missing_classes:
            raise ValueError(
                f"{name} missing classes: {missing_classes}"
            )

    if sum(map(len, splits.values())) != len(dataset):
        raise ValueError("Split size mismatch")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)

    report = {
        "feature_version": FEATURE_VERSION,
        "data_origin": "synthetic",
        "real_world_validation": False,
        "raw_transactions": len(events),
        "failed_transactions": len(failed),
        "feature_count": len(RAW_FEATURES_V2),
        "feature_names": RAW_FEATURES_V2,
        "failure_classes": FAILURE_CLASSES,
        "categories": {},
        "missing_values": {},
        "splits": {},
        "automatic_recovery_approved": False,
    }

    print("\nDATASET SPLITS")
    print("-" * 70)

    for name, split in splits.items():

        split.to_csv(
            OUTPUT_DIR / f"{name}.csv",
            index=False,
        )

        report["splits"][name] = {
            "rows": len(split),
            "start": str(split["timestamp"].min()),
            "end": str(split["timestamp"].max()),
            "class_distribution": {
                str(k): int(v)
                for k, v in split[TARGET_COLUMN]
                .value_counts().items()
            },
        }

        print(f"{name:15s}: {len(split):6d} rows")

    print("\nCATEGORICAL FEATURE COVERAGE")
    print("-" * 70)

    for column in CATEGORICAL_FEATURES:

        categories = sorted(
            dataset[column].unique().tolist()
        )

        report["categories"][column] = categories

        print(f"{column}: {categories}")

    print("\nFEATURE AVAILABILITY")
    print("-" * 70)

    for column in NUMERIC_FEATURES:

        missing = int(dataset[column].isna().sum())

        report["missing_values"][column] = missing

        available = len(dataset) - missing

        percentage = available / len(dataset) * 100

        print(
            f"{column:35s}: "
            f"{available}/{len(dataset)} "
            f"({percentage:.2f}%)"
        )

    save_feature_contract(CONTRACT_PATH)

    REPORT_PATH.write_text(
        json.dumps(report, indent=4),
        encoding="utf-8",
    )

    print("\n" + "=" * 70)
    print("MODEL V2 DATASET SUMMARY")
    print("=" * 70)

    print("Feature version:", FEATURE_VERSION)
    print("Raw features:", len(RAW_FEATURES_V2))
    print("Failure classes:", len(FAILURE_CLASSES))
    print("Training data:", OUTPUT_DIR)
    print("Feature contract:", CONTRACT_PATH)
    print("Dataset report:", REPORT_PATH)
    print("Chronological isolation: PASSED")
    print("Automatic recovery: NOT APPROVED")
    print("Status: PASSED")

    return 0

if __name__ == "__main__":
    raise SystemExit(main())
