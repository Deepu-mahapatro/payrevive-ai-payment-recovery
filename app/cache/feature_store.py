"""Store and retrieve payment feature snapshots using Redis."""

import re

from datetime import datetime, timezone, timedelta
from typing import Any, Mapping

from pydantic import (
    BaseModel,
    ConfigDict,
    ValidationError,
    model_validator,
)

from app.cache.cache_keys import CacheKeys
from app.cache.cache_policy import CacheTTL
from app.cache.cache_service import cache_service

from app.features.feature_schema import (
    get_missing_features,
)

from app.ml.feature_engineering import (
    RAW_FEATURES,
    CATEGORICAL_FEATURES,
    INTEGER_FEATURES,
    RATE_FEATURES,
    BOOLEAN_FEATURES,
)


FEATURE_STORE_VERSION = "1.0.0"

FEATURE_STORE_TTL_SECONDS = int(
    CacheTTL.FEATURES
)


class FeatureStoreError(ValueError):
    """Represent invalid feature store information."""


def validate_payment_identifier(
    payment_id: str,
) -> None:

    if (
        not isinstance(payment_id, str)
        or re.fullmatch(
            r"pay_[A-Za-z0-9_-]{1,96}",
            payment_id,
        ) is None
    ):

        raise FeatureStoreError(
            "Invalid payment identifier"
        )


def validate_feature_timestamp(
    timestamp: datetime,
) -> None:

    if (
        not isinstance(timestamp, datetime)
        or timestamp.utcoffset() is None
    ):

        raise FeatureStoreError(
            "Feature timestamp must be timezone-aware"
        )


class FeatureSnapshot(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        frozen=True,
        allow_inf_nan=False,
        hide_input_in_errors=True,
    )

    schema_version: str

    payment_id: str

    reference_time: datetime

    cached_at: datetime

    features: dict[str, Any]

    unavailable_reasons: dict[str, str]

    @model_validator(mode="after")
    def validate_snapshot(self):

        if self.schema_version != FEATURE_STORE_VERSION:

            raise FeatureStoreError(
                "Unsupported feature store version"
            )

        validate_payment_identifier(
            self.payment_id
        )

        validate_feature_timestamp(
            self.reference_time
        )

        validate_feature_timestamp(
            self.cached_at
        )

        if self.reference_time > self.cached_at:

            raise FeatureStoreError(
                "Reference time cannot exceed cache time"
            )

        if set(self.features) != set(RAW_FEATURES):

            raise FeatureStoreError(
                "Invalid raw feature coverage"
            )

        for name, value in self.features.items():

            if value is None:
                continue

            if name in CATEGORICAL_FEATURES:

                if (
                    not isinstance(value, str)
                    or not value.strip()
                ):

                    raise FeatureStoreError(
                        f"Invalid categorical feature: {name}"
                    )

            elif name in INTEGER_FEATURES:

                if type(value) is not int or value < 0:

                    raise FeatureStoreError(
                        f"Invalid integer feature: {name}"
                    )

                if name == "hour_of_day" and value > 23:

                    raise FeatureStoreError(
                        "Invalid hour of day"
                    )

                if name == "day_of_week" and value > 6:

                    raise FeatureStoreError(
                        "Invalid day of week"
                    )

            elif name in RATE_FEATURES:

                if (
                    type(value) not in (int, float)
                    or not 0 <= value <= 1
                ):

                    raise FeatureStoreError(
                        f"Invalid rate feature: {name}"
                    )

            elif name in BOOLEAN_FEATURES:

                if type(value) is not bool:

                    raise FeatureStoreError(
                        f"Invalid boolean feature: {name}"
                    )

            else:

                raise FeatureStoreError(
                    f"Unsupported feature: {name}"
                )

        missing_features = set(
            get_missing_features(self.features)
        )

        if set(self.unavailable_reasons) != missing_features:

            raise FeatureStoreError(
                "Unavailable feature reason coverage mismatch"
            )

        for reason in self.unavailable_reasons.values():

            if not reason.strip():

                raise FeatureStoreError(
                    "Unavailable feature reason cannot be empty"
                )

        return self

    @property
    def missing_features(self) -> tuple[str, ...]:

        return get_missing_features(
            self.features
        )

    @property
    def available_feature_count(self) -> int:

        return (
            len(RAW_FEATURES)
            - len(self.missing_features)
        )

    @property
    def missing_feature_count(self) -> int:

        return len(
            self.missing_features
        )

    @property
    def is_complete(self) -> bool:

        return not self.missing_features

    @property
    def is_expired(self) -> bool:

        now = datetime.now(
            timezone.utc
        )

        expiration_time = (
            self.cached_at
            + timedelta(
                seconds=FEATURE_STORE_TTL_SECONDS
            )
        )

        return (
            self.cached_at > now
            or now >= expiration_time
        )

    def get_ordered_features(self) -> dict[str, Any]:

        return {
            name: self.features[name]
            for name in RAW_FEATURES
        }

    def to_cache_payload(self) -> dict[str, Any]:

        return self.model_dump(
            mode="json"
        )


def build_feature_snapshot(
    *,
    payment_id: str,
    reference_time: datetime,
    features: Mapping[str, Any],
    unavailable_reasons: Mapping[str, str],
) -> FeatureSnapshot:

    validate_payment_identifier(
        payment_id
    )

    validate_feature_timestamp(
        reference_time
    )

    if not isinstance(features, Mapping):

        raise FeatureStoreError(
            "Features must be a mapping"
        )

    if not isinstance(
        unavailable_reasons,
        Mapping,
    ):

        raise FeatureStoreError(
            "Unavailable reasons must be a mapping"
        )

    if set(features) != set(RAW_FEATURES):

        raise FeatureStoreError(
            "Invalid raw feature coverage"
        )

    ordered_features = {
        name: features[name]
        for name in RAW_FEATURES
    }

    return FeatureSnapshot(

        schema_version=FEATURE_STORE_VERSION,

        payment_id=payment_id,

        reference_time=reference_time.astimezone(
            timezone.utc
        ),

        cached_at=datetime.now(
            timezone.utc
        ),

        features=ordered_features,

        unavailable_reasons=dict(
            unavailable_reasons
        ),
    )


class FeatureStore:

    async def set_features(
        self,
        *,
        snapshot: FeatureSnapshot,
    ) -> bool:

        if not isinstance(
            snapshot,
            FeatureSnapshot,
        ):

            raise FeatureStoreError(
                "Invalid feature snapshot"
            )

        # Revalidate mutable dictionary contents.
        validated_snapshot = (
            FeatureSnapshot.model_validate_json(
                snapshot.model_dump_json()
            )
        )

        if validated_snapshot.is_expired:

            return False

        remaining_ttl = int(
            (
                validated_snapshot.cached_at
                + timedelta(
                    seconds=FEATURE_STORE_TTL_SECONDS
                )
                - datetime.now(timezone.utc)
            ).total_seconds()
        )

        if remaining_ttl <= 0:

            return False

        key = CacheKeys.features(
            validated_snapshot.payment_id
        )

        return await cache_service.set(

            key,

            validated_snapshot.to_cache_payload(),

            ttl=remaining_ttl,
        )

    async def get_features(
        self,
        *,
        payment_id: str,
    ) -> FeatureSnapshot | None:

        validate_payment_identifier(
            payment_id
        )

        key = CacheKeys.features(
            payment_id
        )

        payload = await cache_service.get(
            key
        )

        if not isinstance(payload, dict):

            return None

        try:

            import json

            snapshot = (
                FeatureSnapshot.model_validate_json(
                    json.dumps(
                        payload,
                        allow_nan=False,
                    )
                )
            )

        except (
            ValidationError,
            ValueError,
            TypeError,
        ):

            return None

        if snapshot.payment_id != payment_id:

            return None

        if snapshot.is_expired:

            return None

        return snapshot

    async def invalidate_features(
        self,
        *,
        payment_id: str,
    ) -> bool:

        validate_payment_identifier(
            payment_id
        )

        key = CacheKeys.features(
            payment_id
        )

        return await cache_service.delete(
            key
        )

    async def exists(
        self,
        *,
        payment_id: str,
    ) -> bool:

        snapshot = await self.get_features(
            payment_id=payment_id
        )

        return snapshot is not None

    async def get_ttl(
        self,
        *,
        payment_id: str,
    ) -> int | None:

        validate_payment_identifier(
            payment_id
        )

        key = CacheKeys.features(
            payment_id
        )

        return await cache_service.get_ttl(
            key
        )


feature_store = FeatureStore()