"""Define recovery outcome tracking contracts."""

from datetime import datetime

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from app.schemas.recovery_outcome import (
    OutcomeSource,
    RecoveryOutcomeResult,
)


class RecoveryPaymentObservation(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        hide_input_in_errors=True,
    )

    payment_id: str = Field(
        pattern=r"^pay_[A-Za-z0-9_-]{1,96}$",
        max_length=100,
    )

    order_id: str | None = None

    payment_status: str = Field(
        min_length=1,
        max_length=30,
    )

    order_status: str | None = Field(
        default=None,
        max_length=30,
    )

    payment_amount_paise: int = Field(
        gt=0,
    )

    order_amount_paise: int | None = Field(
        default=None,
        gt=0,
    )

    order_amount_paid_paise: int | None = Field(
        default=None,
        ge=0,
    )

    order_amount_due_paise: int | None = Field(
        default=None,
        ge=0,
    )

    payment_captured: bool

    order_attempts: int | None = Field(
        default=None,
        ge=0,
    )

    currency: str = Field(
        pattern=r"^[A-Z]{3}$",
    )

    payment_updated_at: datetime

    order_updated_at: datetime | None = None

    observed_at: datetime

    @model_validator(mode="after")
    def validate_observation(self):

        timestamps = (
            self.payment_updated_at,
            self.order_updated_at,
            self.observed_at,
        )

        for timestamp in timestamps:

            if (
                timestamp is not None
                and timestamp.utcoffset() is None
            ):

                raise ValueError(
                    "Observation timestamps must be timezone-aware."
                )

        order_fields = (
            self.order_status,
            self.order_amount_paise,
            self.order_amount_paid_paise,
            self.order_amount_due_paise,
            self.order_attempts,
            self.order_updated_at,
        )

        if self.order_id is None:

            if any(
                value is not None
                for value in order_fields
            ):

                raise ValueError(
                    "Order data requires an order identifier."
                )

        else:

            if any(
                value is None
                for value in order_fields
            ):

                raise ValueError(
                    "Incomplete order observation."
                )

            if (
                self.order_amount_paid_paise
                + self.order_amount_due_paise
                != self.order_amount_paise
            ):

                raise ValueError(
                    "Order amount reconciliation failed."
                )

        return self


class RecoveryOutcomeTrackingResult(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        hide_input_in_errors=True,
    )

    outcome: RecoveryOutcomeResult

    observation: RecoveryPaymentObservation

    @model_validator(mode="after")
    def validate_tracking_identity(self):

        if (
            self.outcome.outcome_source
            != OutcomeSource.DATABASE
        ):

            raise ValueError(
                "Tracking requires a database outcome."
            )

        if (
            self.outcome.payment_id
            != self.observation.payment_id
        ):

            raise ValueError(
                "Tracking payment identity mismatch."
            )

        if (
            self.outcome.order_id
            != self.observation.order_id
        ):

            raise ValueError(
                "Tracking order identity mismatch."
            )

        if (
            self.outcome.currency
            != self.observation.currency
        ):

            raise ValueError(
                "Tracking currency mismatch."
            )

        if (
            self.outcome.outstanding_amount_paise
            != self.observation.order_amount_due_paise
        ):

            raise ValueError(
                "Tracking outstanding amount mismatch."
            )

        if (
            self.outcome.observed_at
            != self.observation.observed_at
        ):

            raise ValueError(
                "Tracking observation timestamp mismatch."
            )

        if self.outcome.outcome_verified:

            raise ValueError(
                "Recovery attribution has not been verified."
            )

        return self