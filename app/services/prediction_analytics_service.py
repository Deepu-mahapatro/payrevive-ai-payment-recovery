"""Aggregate stored ML predictions and SHAP explanations."""

from collections import Counter, defaultdict

from decimal import Decimal

from math import isclose, isfinite

from app.db.session import AsyncSessionLocal

from app.schemas.analytics import AnalyticsRequest

from app.schemas.prediction_analytics import (
    PredictionAnalyticsResponse,
    SHAPAnalyticsSummary,
    SHAPImportanceGroup,
    SHAPFeatureImportance,
)

from app.repositories.prediction_analytics_repository import (
    PredictionAnalyticsRepository,
)

from app.services.analytics_aggregation_service import (
    analytics_aggregation_service,
)

from app.services.analytics_calculation_service import (
    analytics_calculation_service,
)


class PredictionAnalyticsService:

    def __init__(self):

        self.aggregation = analytics_aggregation_service

        self.calculator = analytics_calculation_service

    @staticmethod
    def category(value) -> str:

        if value is None:
            return "UNAVAILABLE"

        if not isinstance(value, str):
            raise ValueError("Invalid category.")

        return value.strip() or "UNAVAILABLE"

    def distribution(
        self,
        rows: list[dict],
        field: str,
    ):

        counts = Counter(
            self.category(row[field])
            for row in rows
        )

        return self.aggregation.aggregate_distribution(
            counts=dict(counts)
        )

    @staticmethod
    def validate_explanation(
        explanation: dict,
        predicted_cause: str,
    ) -> list[tuple[str, Decimal]]:

        if not isinstance(explanation, dict):
            raise ValueError("Invalid explanation.")

        if explanation.get("method") != "SHAP":
            raise ValueError("Invalid explanation method.")

        if explanation.get("explained_class") != predicted_cause:
            raise ValueError("Explained class mismatch.")

        output_space = explanation.get("output_space")

        if not isinstance(output_space, str) or not output_space.strip():
            raise ValueError("Missing SHAP output space.")

        contributions = explanation.get(
            "all_feature_contributions"
        )

        if not isinstance(contributions, list) or not contributions:
            raise ValueError("Missing SHAP contributions.")

        validated = []

        seen = set()

        for contribution in contributions:

            if not isinstance(contribution, dict):
                raise ValueError("Invalid feature contribution.")

            feature = contribution.get("feature")

            value = contribution.get("shap_value")

            absolute = contribution.get(
                "absolute_contribution"
            )

            if not isinstance(feature, str) or not feature.strip():
                raise ValueError("Invalid feature name.")

            if feature in seen:
                raise ValueError("Duplicate feature.")

            for number in (value, absolute):

                if (
                    isinstance(number, bool)
                    or not isinstance(number, (int, float))
                    or not isfinite(number)
                ):
                    raise ValueError("Invalid SHAP value.")

            if absolute < 0:
                raise ValueError("Negative absolute contribution.")

            if not isclose(
                abs(value),
                absolute,
                rel_tol=1e-6,
                abs_tol=1e-9,
            ):
                raise ValueError("SHAP contribution mismatch.")

            seen.add(feature)

            validated.append(
                (
                    feature,
                    Decimal(str(abs(value))),
                )
            )

        return validated

    def aggregate_shap(
        self,
        rows: list[dict],
    ) -> SHAPAnalyticsSummary:

        available = 0

        unavailable = 0

        invalid = 0

        group_counts = Counter()

        feature_values = defaultdict(
            lambda: defaultdict(list)
        )

        for row in rows:

            explanation = row["explanation"]

            if explanation is None:

                unavailable += 1

                continue

            try:

                # Adapt raw V2 SHAP contributions for analytics.
                # Preserve the original stored explanation.
                if (
                    str(row.get("model_version") or "").startswith("2.")
                    and isinstance(explanation, dict)
                    and "all_feature_contributions" not in explanation
                ):
                    raw = explanation.get("all_features")

                    if not isinstance(raw, dict) or not raw:
                        raise ValueError("Missing V2 SHAP contributions.")

                    if explanation.get("status") != "AVAILABLE":
                        raise ValueError("V2 explanation unavailable.")

                    if explanation.get("output_space") != "calibrated_probability":
                        raise ValueError("Invalid V2 SHAP output space.")

                    contributions_v2 = []

                    for feature, value in raw.items():

                        if (
                            isinstance(value, bool)
                            or not isinstance(value, (int, float))
                            or not isfinite(value)
                        ):
                            raise ValueError("Invalid V2 SHAP contribution.")

                        contributions_v2.append({
                            "feature": feature,
                            "shap_value": value,
                            "absolute_contribution": abs(value),
                        })

                    explanation = {
                        **explanation,
                        "method": "SHAP",
                        "explained_class": row["predicted_cause"],
                        "all_feature_contributions": contributions_v2,
                    }

                if not row["model_version"]:
                    raise ValueError("Missing model version.")

                if not row["calibration_version"]:
                    raise ValueError("Missing calibration version.")

                contributions = self.validate_explanation(
                    explanation,
                    row["predicted_cause"],
                )

                key = (
                    row["model_version"],
                    row["calibration_version"],
                    explanation["explained_class"],
                    explanation["output_space"],
                )

            except (
                ValueError,
                TypeError,
                KeyError,
                OverflowError,
            ):

                invalid += 1

                continue

            available += 1

            group_counts[key] += 1

            for feature, value in contributions:

                feature_values[key][feature].append(
                    value
                )

        groups = []

        for key in sorted(group_counts):

            features = []

            for feature, values in feature_values[key].items():

                features.append(
                    SHAPFeatureImportance(

                        feature=feature,

                        sample_count=len(values),

                        mean_absolute_shap_value=(
                            self.calculator.average(
                                values,
                                precision=6,
                            )
                        ),
                    )
                )

            features.sort(
                key=lambda item: (
                    -item.mean_absolute_shap_value,
                    item.feature,
                )
            )

            groups.append(
                SHAPImportanceGroup(

                    model_version=key[0],

                    calibration_version=key[1],

                    explained_class=key[2],

                    output_space=key[3],

                    explanation_count=group_counts[key],

                    features=tuple(features),
                )
            )

        return SHAPAnalyticsSummary(

            available_explanations=available,

            unavailable_explanations=unavailable,

            invalid_explanations=invalid,

            explanation_coverage=(
                self.calculator.percentage(
                    available,
                    len(rows),
                )
            ),

            importance_groups=tuple(groups),
        )

    def build_response(
        self,
        *,
        request: AnalyticsRequest,
        rows: list[dict],
        source: str,
    ) -> PredictionAnalyticsResponse:

        identifiers = [
            row["id"]
            for row in rows
        ]

        if len(identifiers) != len(set(identifiers)):
            raise ValueError("Duplicate prediction records.")

        confidence_scores = [
            row["confidence"]
            for row in rows
            if row["confidence"] is not None
        ]

        latency_values = [
            row["latency_ms"]
            for row in rows
        ]

        response = PredictionAnalyticsResponse(

            metadata=self.aggregation.build_metadata(

                date_range=request.date_range,

                source=source,

                currency=request.currency,
            ),

            predictions=self.aggregation.aggregate_predictions(

                total_predictions=len(rows),

                confidence_scores=confidence_scores,
            ),

            diagnosis_status_distribution=(
                self.distribution(
                    rows,
                    "diagnosis_status",
                )
            ),

            predicted_cause_distribution=(
                self.distribution(
                    rows,
                    "predicted_cause",
                )
            ),

            confidence_level_distribution=(
                self.distribution(
                    rows,
                    "confidence_level",
                )
            ),

            model_version_distribution=(
                self.distribution(
                    rows,
                    "model_version",
                )
            ),

            calibration_version_distribution=(
                self.distribution(
                    rows,
                    "calibration_version",
                )
            ),

            average_prediction_latency_ms=(
                self.calculator.average(
                    latency_values,
                    precision=2,
                )
            ),

            shap=self.aggregate_shap(rows),
        )

        return PredictionAnalyticsResponse.model_validate_json(
            response.model_dump_json()
        )

    async def get_analytics(
        self,
        *,
        request: AnalyticsRequest,
    ) -> PredictionAnalyticsResponse:

        request = AnalyticsRequest.model_validate_json(
            request.model_dump_json()
        )

        async with AsyncSessionLocal() as session:

            repository = PredictionAnalyticsRepository(
                session
            )

            rows = await repository.collect(request)

        return self.build_response(

            request=request,

            rows=rows,

            source="DATABASE",
        )


prediction_analytics_service = PredictionAnalyticsService()