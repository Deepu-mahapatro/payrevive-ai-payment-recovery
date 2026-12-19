"""Define Redis cache expiration policies."""

from enum import IntEnum

from app.core.config import get_api_settings


class CacheTTL(IntEnum):

    ORDER = 300
    PAYMENT = 60
    DOWNTIME = 60
    FEATURES = 900
    PREDICTION = 300
    RECOVERY_FEEDBACK = 300
    RECOVERY_DECISION = 300
    RECOVERY_EXECUTION = 300


def get_default_ttl() -> int:

    return get_api_settings().redis_default_ttl