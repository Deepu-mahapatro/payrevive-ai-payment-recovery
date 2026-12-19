"""Verify persisted V2 prediction API responses."""

import asyncio
import argparse
import math

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.cache.redis_client import (
    close_redis_connection,
)

from app.services.prediction_query_service import (
    prediction_query_service,
)


async def main(payment_id):

    try:

        async with AsyncSessionLocal() as session:

            prediction = await (
                prediction_query_service.get_prediction(
                    session,
                    payment_id=payment_id,
                )
            )

            explanation = await (
                prediction_query_service.get_explanation(
                    session,
                    payment_id=payment_id,
                )
            )

        p = prediction.model_dump(mode="json")
        e = explanation.model_dump(mode="json")

        assert p["model_version"] == "2.0.0"

        print("[PASSED] Model version")

        assert len(p["input_features"]) == 21

        print("[PASSED] All 21 feature keys")

        probabilities = p["class_probabilities"]

        assert len(probabilities) == 7

        assert math.isclose(
            sum(probabilities.values()),
            1.0,
            abs_tol=1e-6,
        )

        print("[PASSED] Seven class probabilities")

        assert p["explanation_status"] == "AVAILABLE"

        assert p["explanation"] is not None

        print("[PASSED] Prediction explanation exposed")

        assert e["explanation_status"] == "AVAILABLE"

        x = e["explanation"]

        assert x is not None

        assert x["output_space"] == (
            "calibrated_probability"
        )

        print("[PASSED] SHAP output space")

        assert len(
            x["all_feature_contributions"]
        ) == 21

        print("[PASSED] All 21 SHAP contributions")

        assert x["additivity_error"] <= 1e-5

        print("[PASSED] SHAP additivity")

        assert p["explanation"] == x

        print("[PASSED] Explanation consistency")

        assert p["recovery_blocked"] is True

        assert (
            p["automatic_payment_retry_allowed"]
            is False
        )

        assert p["manual_review_required"] is True

        print("[PASSED] Recovery safety")

        print()
        print("=" * 65)
        print("V2 PREDICTION API SUMMARY")
        print("=" * 65)

        print("Payment:", payment_id)
        print("Model:", p["model_version"])
        print("Status:", p["diagnosis_status"])
        print("Cause:", p["predicted_cause"])
        print("Confidence:", p["confidence"])
        print("Source:", p["source"])

        print()
        print("CLASS PROBABILITIES")

        for cause, value in sorted(
            probabilities.items(),
            key=lambda item: item[1],
            reverse=True,
        ):
            print(f"{cause:25} {value:.4%}")

        print()
        print("TOP FIVE SHAP CONTRIBUTIONS")

        for row in x["top_features"]:
            print(
                f"{row['feature']:35} "
                f"{row['shap_value']:+.6f}"
            )

        print()
        print("Output space:", x["output_space"])
        print("Additivity error:", x["additivity_error"])
        print("Total contributions:", len(
            x["all_feature_contributions"]
        ))

        print("=" * 65)
        print("PREDICTION API V2: PASSED")
        print("=" * 65)

    finally:

        try:
            await close_redis_connection()
        finally:
            await close_database_connection()


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--payment-id",
        required=True,
    )

    args = parser.parse_args()

    asyncio.run(main(args.payment_id))
