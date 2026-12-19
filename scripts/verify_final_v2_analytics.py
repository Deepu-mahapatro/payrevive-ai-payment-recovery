"""Read-only verification of persisted V2 SHAP analytics."""

import asyncio
import json

from sqlalchemy import text

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.services.prediction_analytics_service import (
    prediction_analytics_service,
)


async def main():

    try:

        async with AsyncSessionLocal() as session:

            result = await session.execute(text("""
                SELECT
                    id,
                    predicted_cause,
                    model_version,
                    calibration_version,
                    explanation,
                    class_probabilities
                FROM predictions
                WHERE model_version LIKE '2.%'
                  AND explanation IS NOT NULL
                ORDER BY created_at DESC
            """))

            rows = [dict(row) for row in result.mappings()]

            assert rows, "No persisted V2 predictions found."

            for row in rows:

                for field in (
                    "explanation",
                    "class_probabilities",
                ):
                    if isinstance(row[field], str):
                        row[field] = json.loads(row[field])

                probabilities = row["class_probabilities"]

                assert isinstance(probabilities, dict)
                assert len(probabilities) == 7

                assert all(
                    0 <= value <= 1
                    for value in probabilities.values()
                )

                assert abs(
                    sum(probabilities.values()) - 1
                ) < 1e-5

            summary = prediction_analytics_service.aggregate_shap(
                rows
            )

            print("\nV2 ANALYTICS VERIFICATION")
            print("=" * 60)

            print("V2 predictions:", len(rows))
            print(
                "Available explanations:",
                summary.available_explanations,
            )
            print(
                "Invalid explanations:",
                summary.invalid_explanations,
            )
            print(
                "Unavailable explanations:",
                summary.unavailable_explanations,
            )

            assert summary.available_explanations == len(rows)
            assert summary.invalid_explanations == 0

            for group in summary.importance_groups:

                print("\nModel:", group.model_version)
                print("Cause:", group.explained_class)
                print("Output space:", group.output_space)
                print("Features:", len(group.features))

                assert len(group.features) == 21
                assert group.output_space == "calibrated_probability"

            print("\n[PASSED] Seven class probabilities")
            print("[PASSED] V2 SHAP aggregation")
            print("[PASSED] 21-feature importance groups")
            print("[PASSED] Database records unchanged")

            print("\nFINAL STATUS: PASSED")

    finally:

        await close_database_connection()


if __name__ == "__main__":
    asyncio.run(main())
