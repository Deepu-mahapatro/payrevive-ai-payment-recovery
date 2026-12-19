"""Verify prediction and SHAP analytics."""

import asyncio

from copy import deepcopy

from datetime import datetime, timedelta, timezone

from decimal import Decimal

from sqlalchemy import select

from app.db.models.payment import Payment
from app.db.models.prediction import Prediction

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.schemas.analytics import (
    AnalyticsRequest,
    AnalyticsDateRange,
)

from app.schemas.prediction_analytics import (
    PredictionAnalyticsResponse,
)

from app.services.prediction_analytics_service import (
    prediction_analytics_service,
)


class Verification:

    def __init__(self):

        self.passed = 0
        self.failed = 0

    def check(self, description, condition):

        if condition:

            self.passed += 1

            print(f"[PASSED] {description}")

        else:

            self.failed += 1

            print(f"[FAILED] {description}")

    def rejects(self, description, operation):

        try:

            operation()

        except (ValueError, TypeError):

            self.check(description, True)

        else:

            self.check(description, False)

    def finish(self):

        print("\n" + "=" * 65)

        print("PREDICTION AND SHAP ANALYTICS VERIFICATION")

        print("=" * 65)

        print(
            f"Total checks  : "
            f"{self.passed + self.failed}"
        )

        print(f"Passed        : {self.passed}")

        print(f"Failed        : {self.failed}")

        print(
            "Status        : "
            + (
                "PASSED"
                if self.failed == 0
                else "FAILED"
            )
        )

        return 0 if self.failed == 0 else 1


service = prediction_analytics_service


def contribution(feature, value):

    return {

        "feature": feature,

        "shap_value": value,

        "absolute_contribution": abs(value),
    }


def controlled_rows():

    first = {

        "id": 1,

        "diagnosis_status": "ACCEPTED",

        "predicted_cause": "CONTROLLED_CAUSE",

        "confidence": 0.9,

        "confidence_level": "HIGH",

        "model_version": "controlled-model",

        "calibration_version": "controlled-calibration",

        "latency_ms": 10.0,

        "explanation": {

            "method": "SHAP",

            "explained_class": "CONTROLLED_CAUSE",

            "output_space": "controlled-output",

            "all_feature_contributions": [

                contribution("feature_a", 0.6),

                contribution("feature_b", -0.2),
            ],
        },
    }

    second = deepcopy(first)

    second.update({

        "id": 2,

        "diagnosis_status": "UNCERTAIN",

        "confidence": 0.7,

        "confidence_level": "MEDIUM",

        "latency_ms": 20.0,
    })

    second["explanation"][
        "all_feature_contributions"
    ] = [

        contribution("feature_a", -0.4),

        contribution("feature_b", 0.4),
    ]

    third = {

        "id": 3,

        "diagnosis_status": "BLOCKED",

        "predicted_cause": None,

        "confidence": None,

        "confidence_level": None,

        "model_version": None,

        "calibration_version": None,

        "latency_ms": 30.0,

        "explanation": None,
    }

    return [first, second, third]


def build(rows):

    return service.build_response(

        request=AnalyticsRequest(),

        rows=rows,

        source="CONTROLLED_TEST",
    )


def verify_controlled(v):

    rows = controlled_rows()

    response = build(rows)

    group = response.shap.importance_groups[0]

    features = {
        item.feature: item
        for item in group.features
    }

    checks = (

        (
            "Controlled prediction count",
            response.predictions.total_predictions == 3,
        ),

        (
            "Confidence sample count",
            response.predictions.confidence_sample_count == 2,
        ),

        (
            "Average prediction confidence",
            response.predictions.average_prediction_confidence
            == Decimal("0.8000"),
        ),

        (
            "Average prediction latency",
            response.average_prediction_latency_ms
            == Decimal("20.00"),
        ),

        (
            "Diagnosis distribution",
            response.diagnosis_status_distribution.total == 3,
        ),

        (
            "Cause distribution",
            response.predicted_cause_distribution.total == 3,
        ),

        (
            "Confidence distribution",
            response.confidence_level_distribution.total == 3,
        ),

        (
            "Model distribution",
            response.model_version_distribution.total == 3,
        ),

        (
            "Calibration distribution",
            response.calibration_version_distribution.total == 3,
        ),

        (
            "Available explanations",
            response.shap.available_explanations == 2,
        ),

        (
            "Unavailable explanations",
            response.shap.unavailable_explanations == 1,
        ),

        (
            "Invalid explanations",
            response.shap.invalid_explanations == 0,
        ),

        (
            "Explanation coverage",
            response.shap.explanation_coverage
            == Decimal("66.67"),
        ),

        (
            "SHAP group count",
            len(response.shap.importance_groups) == 1,
        ),

        (
            "SHAP group explanation count",
            group.explanation_count == 2,
        ),

        (
            "Feature A importance",
            features["feature_a"].mean_absolute_shap_value
            == Decimal("0.500000"),
        ),

        (
            "Feature B importance",
            features["feature_b"].mean_absolute_shap_value
            == Decimal("0.300000"),
        ),

        (
            "Feature sample count",
            features["feature_a"].sample_count == 2,
        ),

        (
            "Feature importance ordering",
            group.features[0].feature == "feature_a",
        ),

        (
            "Controlled source",
            response.metadata.source == "CONTROLLED_TEST",
        ),

        (
            "Read-only metadata",
            response.metadata.read_only is True,
        ),

        (
            "JSON round-trip",
            PredictionAnalyticsResponse.model_validate_json(
                response.model_dump_json()
            ) == response,
        ),
    )

    for description, condition in checks:

        v.check(description, condition)


def verify_invalid(v):

    invalid_cases = (

        ("shap_value", float("nan")),

        ("shap_value", float("inf")),

        ("shap_value", True),

        ("shap_value", "0.6"),

        ("absolute_contribution", -1),

        ("absolute_contribution", 99),

        ("feature", ""),
    )

    for field, value in invalid_cases:

        rows = controlled_rows()

        rows[0]["explanation"][
            "all_feature_contributions"
        ][0][field] = value

        response = build(rows)

        v.check(

            f"Invalid SHAP rejected: {field}={value}",

            response.shap.invalid_explanations == 1

            and response.shap.available_explanations == 1,
        )

    rows = controlled_rows()

    rows[0]["explanation"][
        "all_feature_contributions"
    ].append(

        contribution("feature_a", 0.1)
    )

    v.check(

        "Duplicate SHAP feature rejected",

        build(rows).shap.invalid_explanations == 1,
    )

    rows = controlled_rows()

    rows[0]["explanation"]["explained_class"] = "WRONG"

    v.check(

        "Explained class mismatch rejected",

        build(rows).shap.invalid_explanations == 1,
    )

    rows = controlled_rows()

    rows[0]["explanation"]["method"] = "UNKNOWN"

    v.check(

        "Invalid explanation method rejected",

        build(rows).shap.invalid_explanations == 1,
    )

    rows = controlled_rows()

    rows[0]["explanation"][
        "all_feature_contributions"
    ] = []

    v.check(

        "Empty SHAP contributions rejected",

        build(rows).shap.invalid_explanations == 1,
    )

    rows = controlled_rows()

    rows[0]["confidence"] = 1.5

    v.rejects(

        "Invalid confidence rejected",

        lambda: build(rows),
    )

    rows = controlled_rows()

    rows[0]["latency_ms"] = -1

    v.rejects(

        "Negative latency rejected",

        lambda: build(rows),
    )

    rows = controlled_rows()

    rows.append(deepcopy(rows[0]))

    v.rejects(

        "Duplicate prediction rejected",

        lambda: build(rows),
    )


def verify_grouping(v):

    changes = (

        ("model_version", "another-model"),

        ("calibration_version", "another-calibration"),

        ("output_space", "another-output"),

        ("explained_class", "another-cause"),
    )

    for field, value in changes:

        rows = controlled_rows()

        if field in (
            "model_version",
            "calibration_version",
        ):

            rows[1][field] = value

        else:

            rows[1]["explanation"][field] = value

            if field == "explained_class":

                rows[1]["predicted_cause"] = value

        response = build(rows)

        v.check(

            f"SHAP grouping: {field}",

            len(response.shap.importance_groups) == 2,
        )


def verify_empty(v, response):

    checks = (

        (
            "Empty prediction count",
            response.predictions.total_predictions == 0,
        ),

        (
            "Empty confidence samples",
            response.predictions.confidence_sample_count == 0,
        ),

        (
            "Empty average confidence",
            response.predictions.average_prediction_confidence
            is None,
        ),

        (
            "Empty latency",
            response.average_prediction_latency_ms is None,
        ),

        (
            "Empty SHAP coverage",
            response.shap.explanation_coverage is None,
        ),

        (
            "Empty SHAP explanations",
            response.shap.available_explanations == 0
            and response.shap.unavailable_explanations == 0
            and response.shap.invalid_explanations == 0,
        ),

        (
            "Empty importance groups",
            response.shap.importance_groups == (),
        ),

        (
            "Empty distributions",
            all(
                item.total == 0
                for item in (
                    response.diagnosis_status_distribution,
                    response.predicted_cause_distribution,
                    response.confidence_level_distribution,
                    response.model_version_distribution,
                    response.calibration_version_distribution,
                )
            ),
        ),
    )

    for description, condition in checks:

        v.check(description, condition)


async def verify_database(v):

    request = AnalyticsRequest()

    response = await service.get_analytics(
        request=request
    )

    async with AsyncSessionLocal() as session:

        result = await session.execute(

            select(

                Prediction.id,

                Prediction.confidence,

                Prediction.latency_ms,

                Prediction.explanation,
            )

            .select_from(Prediction)

            .join(
                Payment,
                Payment.id == Prediction.payment_id,
            )

            .where(

                Payment.currency == request.currency,

                Prediction.created_at
                >= request.date_range.start,

                Prediction.created_at
                < request.date_range.end,
            )
        )

        rows = result.all()

    confidence = [

        Decimal(str(row.confidence))

        for row in rows

        if row.confidence is not None
    ]

    missing_explanations = sum(

        row.explanation is None

        for row in rows
    )

    expected_confidence = (

        sum(confidence) / len(confidence)

        if confidence

        else None
    )

    expected_latency = (

        sum(
            Decimal(str(row.latency_ms))
            for row in rows
        ) / len(rows)

        if rows

        else None
    )

    actual_confidence = (
        response.predictions.average_prediction_confidence
    )

    actual_latency = (
        response.average_prediction_latency_ms
    )

    checks = (

        (
            "Database source",
            response.metadata.source == "DATABASE",
        ),

        (
            "Database prediction count",
            response.predictions.total_predictions == len(rows),
        ),

        (
            "Database confidence sample count",
            response.predictions.confidence_sample_count
            == len(confidence),
        ),

        (
            "Database average confidence",
            (
                actual_confidence is None
                if expected_confidence is None
                else (
                    actual_confidence is not None
                    and abs(
                        actual_confidence - expected_confidence
                    ) <= Decimal("0.00005")
                )
            ),
        ),

        (
            "Database average latency",
            (
                actual_latency is None
                if expected_latency is None
                else (
                    actual_latency is not None
                    and abs(
                        actual_latency - expected_latency
                    ) <= Decimal("0.005")
                )
            ),
        ),

        (
            "Database unavailable explanations",
            response.shap.unavailable_explanations
            == missing_explanations,
        ),

        (
            "Database explanation totals",
            (
                response.shap.available_explanations
                + response.shap.invalid_explanations
                + response.shap.unavailable_explanations
            ) == len(rows),
        ),

        (
            "Database SHAP group totals",
            sum(
                group.explanation_count
                for group in response.shap.importance_groups
            ) == response.shap.available_explanations,
        ),

        (
            "Database read-only analytics",
            response.metadata.read_only is True,
        ),

        (
            "Database execution remains unauthorized",
            response.metadata.execution_authorized is False,
        ),

        (
            "Database learning remains disabled",
            response.metadata.live_learning_enabled is False,
        ),

        (
            "Database deployment remains unapproved",
            response.metadata.deployment_status
            == "NOT_APPROVED",
        ),

        (
            "Database JSON round-trip",
            PredictionAnalyticsResponse.model_validate_json(
                response.model_dump_json()
            ) == response,
        ),
    )

    for description, condition in checks:

        v.check(description, condition)

    print("\nDATABASE PREDICTION AND SHAP ANALYTICS")

    print("-" * 65)

    print(
        response.model_dump_json(indent=2)
    )


async def main():

    verification = Verification()

    try:

        verify_controlled(verification)

        verify_invalid(verification)

        verify_grouping(verification)

        verify_empty(
            verification,
            build([]),
        )

        await verify_database(verification)

        start = datetime(
            1900, 1, 1,
            tzinfo=timezone.utc,
        )

        request = AnalyticsRequest(

            date_range=AnalyticsDateRange(

                start=start,

                end=start + timedelta(days=1),
            )
        )

        empty_response = await service.get_analytics(
            request=request
        )

        verify_empty(
            verification,
            empty_response,
        )

    except Exception as exc:

        verification.check(

            f"Unexpected error: "
            f"{type(exc).__name__}: {exc}",

            False,
        )

    finally:

        await close_database_connection()

    return verification.finish()


if __name__ == "__main__":

    raise SystemExit(
        asyncio.run(main())
    )