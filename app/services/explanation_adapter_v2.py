"""Read-only normalization of persisted SHAP explanations."""

import math


def normalize_explanation(
    explanation,
    *,
    features=None,
    predicted_cause=None,
    confidence=None,
):
    if not isinstance(explanation, dict):
        return None

    # Preserve existing V1 explanations.
    if explanation.get("all_feature_contributions"):
        return explanation

    if explanation.get("status") != "AVAILABLE":
        return None

    if explanation.get("output_space") != (
        "calibrated_probability"
    ):
        return None

    features = features or {}

    contributions = explanation.get("all_features")

    if not isinstance(contributions, dict):
        return None

    if set(contributions) != set(features):
        return None

    if predicted_cause is None or confidence is None:
        return None

    rows = []

    for name, value in contributions.items():

        value = float(value)

        if not math.isfinite(value):
            return None

        rows.append({
            "feature": name,
            "display_name": name.replace(
                "_", " "
            ).capitalize(),
            "feature_value": features.get(name),
            "shap_value": value,
            "absolute_contribution": abs(value),
            "direction": (
                "supporting" if value > 0
                else "opposing" if value < 0
                else "neutral"
            ),
            "description": (
                "Contribution to the calibrated "
                "class probability."
            ),
        })

    rows.sort(
        key=lambda row: row["absolute_contribution"],
        reverse=True,
    )

    baseline = float(explanation["base_value"])

    score = float(confidence)

    reconstructed = baseline + math.fsum(
        row["shap_value"] for row in rows
    )

    error = abs(reconstructed - score)

    if not all(
        math.isfinite(value)
        for value in (
            baseline,
            score,
            reconstructed,
            error,
        )
    ):
        return None

    if error > 1e-5:
        return None

    return {
        "method": "SHAP",
        "explained_class": predicted_cause,
        "output_space": "calibrated_probability",
        "baseline_score": baseline,
        "original_model_score": score,
        "reconstructed_score": reconstructed,
        "additivity_error": error,
        "top_features": rows[:5],
        "supporting_features": [
            row for row in rows
            if row["shap_value"] > 0
        ],
        "opposing_features": [
            row for row in rows
            if row["shap_value"] < 0
        ],
        "all_feature_contributions": rows,
        "summary": (
            "SHAP contributions for "
            + predicted_cause
        ),
        "limitation": (
            "Experimental model trained on synthetic "
            "data. Contributions explain model output, "
            "not the verified cause of payment failure."
        ),
    }
