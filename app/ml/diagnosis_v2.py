"""Experimental Model V2 diagnosis engine."""

import json
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from app.features.feature_contract_v2 import (
    RAW_FEATURES_V2,
    CATEGORICAL_FEATURES,
    NUMERIC_FEATURES,
)

ROOT = Path(__file__).resolve().parents[2]

ARTIFACT_DIR = ROOT / "artifacts/v2"


@lru_cache(maxsize=1)
def load_runtime():

    model = joblib.load(
        ARTIFACT_DIR / "calibrated_model.joblib"
    )

    metadata = json.loads(
        (
            ARTIFACT_DIR / "model_metadata.json"
        ).read_text(encoding="utf-8")
    )

    background = pd.read_csv(
        ARTIFACT_DIR / "shap_background.csv"
    )

    return model, metadata, background


def blocked_result(payment_id, reasons):

    return {
        "payment_id": payment_id,
        "model_version": "2.0.0",
        "diagnosis_status": "BLOCKED",
        "predicted_cause": None,
        "confidence": None,
        "probabilities": None,
        "explanation": None,
        "recovery_blocked": True,
        "automatic_payment_retry_allowed": False,
        "manual_review_required": True,
        "recovery_block_reasons": [
            *reasons,
            "AUTOMATIC_RECOVERY_NOT_APPROVED",
        ],
    }


def validate_features(features, metadata):

    errors = []

    missing = [
        name for name in RAW_FEATURES_V2
        if name not in features
    ]

    if missing:
        return [
            "MISSING_FEATURE_KEYS:" + ",".join(missing)
        ]

    for name in CATEGORICAL_FEATURES:

        value = features[name]

        supported = metadata[
            "supported_categories"
        ][name]

        if not isinstance(value, str) or value not in supported:

            errors.append(
                f"UNSUPPORTED_CATEGORY:{name}"
            )

    for name in NUMERIC_FEATURES:

        value = features[name]

        if pd.isna(value):
            continue

        try:
            if not np.isfinite(float(value)):
                errors.append(
                    f"INVALID_NUMERIC:{name}"
                )
        except (ValueError, TypeError):
            errors.append(
                f"INVALID_NUMERIC:{name}"
            )

    if errors:
        return errors

    def valid_range(name, low, high):

        value = features[name]

        if pd.isna(value):
            return False

        return low <= float(value) <= high

    if (
        pd.isna(features["amount_rupees"])
        or float(features["amount_rupees"]) <= 0
    ):
        errors.append("INVALID_AMOUNT")

    if not valid_range("hour_of_day", 0, 23):
        errors.append("INVALID_HOUR")

    if not valid_range("day_of_week", 0, 6):
        errors.append("INVALID_WEEKDAY")

    if features["is_month_end"] not in (0, 1):
        errors.append("INVALID_MONTH_END")

    for name in [
        "hour_of_day",
        "day_of_week",
    ]:
        value = features[name]

        if not pd.isna(value) and float(value) % 1:
            errors.append(f"INVALID_INTEGER:{name}")

    history_groups = [
        (
            "bank_history_count_1h",
            "bank_history_available",
            ["bank_success_rate_1h"],
            ["bank_failure_count_1h"],
        ),
        (
            "method_history_count_1h",
            "method_history_available",
            ["method_success_rate_1h"],
            [],
        ),
        (
            "customer_history_count_30d",
            "customer_history_available_30d",
            ["customer_success_rate_30d"],
            [],
        ),
        (
            "customer_history_count_7d",
            "customer_history_available_7d",
            [],
            ["customer_failure_count_7d"],
        ),
    ]

    for count_key, flag_key, rates, failures in history_groups:

        count = features[count_key]
        flag = features[flag_key]

        if (
            pd.isna(count)
            or float(count) < 0
            or float(count) % 1
        ):
            errors.append(f"INVALID_COUNT:{count_key}")
            continue

        count = int(count)

        if pd.isna(flag) or flag != int(count > 0):
            errors.append(f"INVALID_FLAG:{flag_key}")

        for metric in rates + failures:

            value = features[metric]

            if count == 0:

                if not pd.isna(value):
                    errors.append(
                        f"UNEXPECTED_HISTORY:{metric}"
                    )

            elif pd.isna(value):

                errors.append(
                    f"MISSING_HISTORY:{metric}"
                )

            elif metric in rates:

                if not 0 <= float(value) <= 1:
                    errors.append(
                        f"INVALID_RATE:{metric}"
                    )

            elif not (
                0 <= float(value) <= count
                and float(value) % 1 == 0
            ):

                errors.append(
                    f"INVALID_FAILURE_COUNT:{metric}"
                )

    return errors


def explain_prediction(
    model,
    background,
    frame,
    class_index,
):

    import shap

    # Convert categorical values to reversible numeric codes
    # for model-agnostic SHAP masking.
    category_maps = {}

    encoded_background = background.copy()
    encoded_frame = frame.copy()

    for column in CATEGORICAL_FEATURES:

        values = sorted(
            set(
                background[column].astype(str)
            ) | set(frame[column].astype(str))
        )

        mapping = {
            value: index
            for index, value in enumerate(values)
        }

        category_maps[column] = values

        encoded_background[column] = (
            background[column].map(mapping)
        )

        encoded_frame[column] = (
            frame[column].map(mapping)
        )

    def predict_encoded(values):

        decoded = pd.DataFrame(
            values,
            columns=RAW_FEATURES_V2,
        )

        for column, categories in category_maps.items():

            decoded[column] = [
                categories[int(value)]
                for value in decoded[column]
            ]

        return model.predict_proba(decoded)[
            :, class_index
        ]

    explainer = shap.Explainer(
        predict_encoded,
        encoded_background.to_numpy(dtype=float),
        algorithm="permutation",
        feature_names=RAW_FEATURES_V2,
    )

    explanation = explainer(
        encoded_frame.to_numpy(dtype=float),
        max_evals=215,
    )

    contributions = np.asarray(
        explanation.values[0],
        dtype=float,
    )

    base_value = float(
        np.asarray(
            explanation.base_values
        ).reshape(-1)[0]
    )

    predicted_probability = float(
        model.predict_proba(frame)[0, class_index]
    )

    reconstructed = (
        base_value + contributions.sum()
    )

    additivity_error = abs(
        reconstructed - predicted_probability
    )

    if (
        not np.isfinite(contributions).all()
        or not np.isfinite(base_value)
        or additivity_error > 1e-5
    ):
        raise RuntimeError(
            "SHAP additivity validation failed"
        )

    ranked = sorted(
        zip(RAW_FEATURES_V2, contributions),
        key=lambda item: abs(item[1]),
        reverse=True,
    )

    return {
        "status": "AVAILABLE",
        "method": "SHAP",
        "output_space": "calibrated_probability",
        "base_value": base_value,
        "additivity_error": float(additivity_error),
        "top_features": [
            {
                "feature": name,
                "contribution": float(value),
            }
            for name, value in ranked[:5]
        ],
        "all_features": {
            name: float(value)
            for name, value in ranked
        },
    }


def diagnose_v2(
    payment_id,
    features,
    include_shap=True,
):

    model, metadata, background = load_runtime()

    errors = validate_features(
        features,
        metadata,
    )

    if errors:
        return blocked_result(payment_id, errors)

    frame = pd.DataFrame(
        [features],
        columns=RAW_FEATURES_V2,
    )

    for column in NUMERIC_FEATURES:

        frame[column] = pd.to_numeric(
            frame[column],
            errors="raise",
        ).astype(float)

    probabilities = model.predict_proba(
        frame
    )[0]

    if (
        not np.isfinite(probabilities).all()
        or not np.isclose(probabilities.sum(), 1.0)
        or (probabilities < 0).any()
        or (probabilities > 1).any()
    ):
        return blocked_result(
            payment_id,
            ["INVALID_MODEL_PROBABILITIES"],
        )

    class_index = int(
        np.argmax(probabilities)
    )

    predicted_cause = str(
        model.classes_[class_index]
    )

    confidence = float(
        probabilities[class_index]
    )

    explanation = None

    if include_shap:

        try:

            explanation = explain_prediction(
                model,
                background,
                frame,
                class_index,
            )

        except Exception as error:

            explanation = {
                "status": "UNAVAILABLE",
                "error": type(error).__name__,
            }

    return {
        "payment_id": payment_id,
        "model_version": "2.0.0",
        "diagnosis_status": "REQUIRES_VERIFICATION",
        "predicted_cause": predicted_cause,
        "confidence": confidence,
        "probabilities": {
            str(label): float(probability)
            for label, probability in zip(
                model.classes_,
                probabilities,
            )
        },
        "explanation": explanation,
        "recovery_blocked": True,
        "automatic_payment_retry_allowed": False,
        "manual_review_required": True,
        "recovery_block_reasons": [
            "REAL_WORLD_VALIDATION_REQUIRED",
            "AUTOMATIC_RECOVERY_NOT_APPROVED",
        ],
    }
