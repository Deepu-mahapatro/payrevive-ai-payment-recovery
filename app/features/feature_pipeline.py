"""Combine payment, historical and contextual feature extraction."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.payment_features import (
    PaymentFeatureContext,
    extract_payment_context,
)

from app.features.historical_features import (
    HistoricalFeatureResult,
    extract_historical_features,
)

from app.features.contextual_features import (
    ContextualFeatureResult,
    extract_contextual_features,
)

from app.features.feature_schema import (
    PaymentFeatureSchema,
    build_feature_schema,
    get_missing_features,
)

from app.cache.feature_store import (
    FeatureSnapshot,
    build_feature_snapshot,
)

from app.ml.feature_engineering import RAW_FEATURES


class FeaturePipelineError(ValueError):
    """Represent invalid feature pipeline results."""


@dataclass(frozen=True, slots=True)
class FeaturePipelineResult:

    payment_context: PaymentFeatureContext

    historical_result: HistoricalFeatureResult

    contextual_result: ContextualFeatureResult

    snapshot: FeatureSnapshot

    validated_features: PaymentFeatureSchema | None

    @property
    def is_complete(self) -> bool:

        return self.snapshot.is_complete

    @property
    def is_schema_valid(self) -> bool:

        return self.validated_features is not None

    @property
    def recovery_blocked(self) -> bool:

        # Recovery execution remains disabled.
        return True

    def get_recovery_block_reasons(self) -> tuple[str, ...]:

        reasons = []

        if self.payment_context.order_status == "paid":

            reasons.append(
                "ORDER_ALREADY_PAID"
            )

        if self.payment_context.order_status is None:

            reasons.append(
                "ORDER_STATUS_UNAVAILABLE"
            )

        if self.payment_context.order_amount_due == 0:

            reasons.append(
                "NO_OUTSTANDING_ORDER_AMOUNT"
            )

        if not self.is_complete:

            reasons.append(
                "INCOMPLETE_ML_FEATURES"
            )

        reasons.append(
            "AUTOMATIC_RECOVERY_NOT_APPROVED"
        )

        return tuple(reasons)

    def to_dict(self) -> dict[str, Any]:

        return {

            "payment_id":
                self.payment_context.payment_id,

            "reference_time":
                self.snapshot.reference_time.isoformat(),

            "total_features":
                len(RAW_FEATURES),

            "available_features":
                self.snapshot.available_feature_count,

            "missing_feature_count":
                self.snapshot.missing_feature_count,

            "missing_features":
                list(self.snapshot.missing_features),

            "features":
                self.snapshot.get_ordered_features(),

            "unavailable_reasons":
                dict(self.snapshot.unavailable_reasons),

            "is_complete":
                self.is_complete,

            "is_schema_valid":
                self.is_schema_valid,

            "observed_historical_statistics":
                self.historical_result.get_observed_statistics(),

            "observed_temporal_statistics":
                self.contextual_result.get_observed_statistics(),

            "order_status":
                self.payment_context.order_status,

            "recovery_blocked":
                self.recovery_blocked,

            "recovery_block_reasons":
                list(self.get_recovery_block_reasons()),
        }


def combine_feature_groups(
    *feature_groups: dict[str, Any],
) -> dict[str, Any]:

    combined_features = {}

    for group in feature_groups:

        duplicate_features = (
            set(combined_features)
            & set(group)
        )

        if duplicate_features:

            raise FeaturePipelineError(
                "Duplicate feature fields: "
                + ", ".join(
                    sorted(duplicate_features)
                )
            )

        combined_features.update(
            group
        )

    missing_keys = (
        set(RAW_FEATURES)
        - set(combined_features)
    )

    unexpected_keys = (
        set(combined_features)
        - set(RAW_FEATURES)
    )

    if missing_keys:

        raise FeaturePipelineError(
            "Missing feature fields: "
            + ", ".join(sorted(missing_keys))
        )

    if unexpected_keys:

        raise FeaturePipelineError(
            "Unexpected feature fields: "
            + ", ".join(sorted(unexpected_keys))
        )

    return {

        name: combined_features[name]

        for name in RAW_FEATURES
    }


def combine_unavailable_reasons(
    *,
    features: dict[str, Any],
    reason_groups: tuple[dict[str, str], ...],
) -> dict[str, str]:

    combined_reasons = {}

    for group in reason_groups:

        duplicates = (
            set(combined_reasons)
            & set(group)
        )

        if duplicates:

            raise FeaturePipelineError(
                "Duplicate unavailable feature reasons"
            )

        combined_reasons.update(
            group
        )

    missing_features = set(
        get_missing_features(features)
    )

    if set(combined_reasons) != missing_features:

        raise FeaturePipelineError(
            "Unavailable feature reason coverage mismatch"
        )

    return {

        name: combined_reasons[name]

        for name in RAW_FEATURES

        if name in combined_reasons
    }


async def build_feature_pipeline_result(
    session: AsyncSession,
    *,
    context: PaymentFeatureContext,
) -> FeaturePipelineResult:

    historical_result = (
        await extract_historical_features(
            session,
            context=context,
        )
    )

    contextual_result = (
        extract_contextual_features(
            context=context,
        )
    )

    if (
        historical_result.reference_time
        != context.payment_created_at
    ):

        raise FeaturePipelineError(
            "Historical reference timestamp mismatch"
        )

    if (
        contextual_result.reference_time
        != context.payment_created_at
    ):

        raise FeaturePipelineError(
            "Contextual reference timestamp mismatch"
        )

    features = combine_feature_groups(

        context.get_payment_features(),

        historical_result.get_historical_features(),

        contextual_result.get_contextual_features(),
    )

    unavailable_reasons = combine_unavailable_reasons(

        features=features,

        reason_groups=(

            context.get_unavailable_feature_reasons(),

            historical_result.get_unavailable_feature_reasons(),

            contextual_result.get_unavailable_feature_reasons(),
        ),
    )

    snapshot = build_feature_snapshot(

        payment_id=context.payment_id,

        reference_time=context.payment_created_at,

        features=features,

        unavailable_reasons=unavailable_reasons,
    )

    validated_features = None

    if snapshot.is_complete:

        validated_features = build_feature_schema(
            snapshot.get_ordered_features()
        )

    return FeaturePipelineResult(

        payment_context=context,

        historical_result=historical_result,

        contextual_result=contextual_result,

        snapshot=snapshot,

        validated_features=validated_features,
    )


async def run_feature_pipeline(
    session: AsyncSession,
    *,
    payment_id: str,
) -> FeaturePipelineResult:

    context = await extract_payment_context(

        session,

        payment_id=payment_id,
    )

    return await build_feature_pipeline_result(

        session,

        context=context,
    )