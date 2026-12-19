"""Adapt Model V2 results to the existing prediction repository."""

import math
import time

from app.ml.diagnosis_v2 import diagnose_v2

MODEL_VERSION = "2.0.0"
CALIBRATION_VERSION = "2.0.0-sigmoid"


def diagnose_for_repository_v2(
    *,
    payment_id,
    features,
):

    start = time.perf_counter()

    raw = diagnose_v2(
        payment_id=payment_id,
        features=features,
        include_shap=True,
    )

    status = raw["diagnosis_status"]

    diagnosis = dict(raw)

    probabilities = raw.get("probabilities")

    if probabilities is not None:

        explanation = raw.get("explanation") or {}

        if explanation.get("status") != "AVAILABLE":
            raise RuntimeError("V2ExplanationUnavailable")

        values = sorted(
            probabilities.values(),
            reverse=True,
        )

        entropy = -sum(
            p * math.log(p)
            for p in values
            if p > 0
        ) / math.log(len(values))

        diagnosis["normalized_entropy"] = max(
            0.0, min(1.0, entropy)
        )

        diagnosis["probability_margin"] = (
            values[0] - values[1]
        )

        # Conservative experimental confidence label.
        diagnosis["confidence_level"] = "LOW"

        diagnosis["calibration_method"] = "sigmoid"

        diagnosis["explanation_status"] = "AVAILABLE"

    else:

        diagnosis["normalized_entropy"] = None
        diagnosis["probability_margin"] = None
        diagnosis["confidence_level"] = None
        diagnosis["calibration_method"] = None
        diagnosis["explanation_status"] = "UNAVAILABLE"

    measurements = ("bank_success_rate_1h", "bank_failure_count_1h", "method_success_rate_1h",
                    "customer_success_rate_30d", "customer_failure_count_7d")
    observed = sum(features.get(key) is not None for key in measurements)
    result = {
        "payment_id": payment_id,
        "diagnosis_status": status,
        "diagnosis": diagnosis,
        "compatibility": {
            "feature_version": MODEL_VERSION,
            "feature_count": len(features),
            "historical_mode": ("cold_start" if not observed else
                                "complete" if observed == len(measurements) else "partial"),
            "available_feature_count": sum(value is not None for value in features.values()),
            "missing_features": [key for key, value in features.items() if value is None],
            "status": (
                "COMPATIBLE"
                if probabilities is not None
                else "BLOCKED"
            ),
        },
        "block_reasons": raw["recovery_block_reasons"],
        "recovery_blocked": True,
        "automatic_payment_retry_allowed": False,
        "manual_review_required": True,
        "latency_ms": (
            time.perf_counter() - start
        ) * 1000,
    }

    return result
