"""Generate standardized Redis keys for backend services."""

import re

from app.core.config import get_api_settings


class CacheKeys:
    """Build environment-specific Redis keys."""

    PREFIX = "payment_recovery"

    @classmethod
    def _build(cls, category: str, identifier: str) -> str:

        if not isinstance(identifier, str):
            raise ValueError("Cache identifier must be a string.")

        if not re.fullmatch(r"[A-Za-z0-9_-]{1,150}", identifier):
            raise ValueError("Invalid cache identifier.")

        environment = get_api_settings().app_environment

        return (
            f"{cls.PREFIX}:{environment}:"
            f"{category}:{identifier}"
        )

    @classmethod
    def order(cls, order_id: str) -> str:
        return cls._build("order", order_id)

    @classmethod
    def payment(cls, payment_id: str) -> str:
        return cls._build("payment", payment_id)

    @classmethod
    def downtime(cls, downtime_id: str) -> str:
        return cls._build("downtime", downtime_id)
    
    @classmethod
    def recovery_execution(
        cls,
        payment_id: str,
    ) -> str:

        return cls._build(
            "recovery_execution",
            payment_id,
        )
    
    @classmethod
    def recovery_feedback(
        cls,
        payment_id: str,
    ) -> str:

        return cls._build(
            "recovery_feedback",
            payment_id,
        )
        
    @classmethod
    def features(cls, payment_id: str) -> str:
        return cls._build("features", payment_id)

    @classmethod
    def prediction(cls, prediction_id: str) -> str:
        return cls._build("prediction", prediction_id)
    @classmethod
    def recovery_decision(
        cls,
        payment_id: str,
    ) -> str:

        return cls._build(
            "recovery_decision",
            payment_id,
        )