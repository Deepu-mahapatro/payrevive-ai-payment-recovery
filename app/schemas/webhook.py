"""Defines webhook event, entity and response schemas."""

from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)


class RazorpayWebhookEvent(BaseModel):

    model_config = ConfigDict(extra="ignore")

    entity: Literal["event"]
    account_id: str = Field(min_length=1)
    event: str = Field(min_length=1)
    contains: list[str] = Field(default_factory=list)
    payload: dict[str, Any]
    created_at: int = Field(gt=0, strict=True)


class WebhookPaymentEntity(BaseModel):

    model_config = ConfigDict(extra="ignore")

    id: str = Field(pattern=r"^pay_[A-Za-z0-9]+$")
    order_id: str | None = None

    amount: int = Field(gt=0, strict=True)
    currency: str
    status: str
    method: str | None = None
    captured: bool

    error_code: str | None = None
    error_description: str | None = None
    error_source: str | None = None
    error_step: str | None = None
    error_reason: str | None = None


class WebhookOrderEntity(BaseModel):

    model_config = ConfigDict(extra="ignore")

    id: str = Field(pattern=r"^order_[A-Za-z0-9]+$")
    amount: int = Field(gt=0, strict=True)
    amount_paid: int = Field(ge=0, strict=True)
    amount_due: int = Field(ge=0, strict=True)
    currency: str
    status: str


class WebhookDowntimeEntity(BaseModel):

    model_config = ConfigDict(
        extra="ignore",
        strict=True,
        hide_input_in_errors=True,
    )

    id: str = Field(
        pattern=r"^down_[A-Za-z0-9]+$",
        max_length=100,
    )

    entity: Literal["payment.downtime"]

    method: str = Field(
        pattern=r"^[a-z][a-z0-9_]*$",
        max_length=30,
    )

    begin: int = Field(gt=0, le=253402300799)

    end: int | None = Field(
        default=None,
        gt=0,
        le=253402300799,
    )

    status: Literal[
        "started",
        "updated",
        "resolved",
    ]

    scheduled: bool

    severity: str = Field(
        pattern=r"^[a-z][a-z0-9_]*$",
        max_length=30,
    )

    instrument: dict[str, str]

    instrument_schema: list[str]

    created_at: int = Field(
        gt=0,
        le=253402300799,
    )

    updated_at: int = Field(
        gt=0,
        le=253402300799,
    )

    @model_validator(mode="after")
    def validate_downtime(self):

        if self.end is not None and self.end < self.begin:
            raise ValueError("Invalid downtime period.")

        if self.status == "resolved" and self.end is None:
            raise ValueError(
                "Resolved downtime requires an end time."
            )

        if self.updated_at < self.created_at:
            raise ValueError("Invalid downtime update timestamp.")

        if len(self.instrument) > 20:
            raise ValueError("Too many instrument fields.")

        if len(self.instrument_schema) > 20:
            raise ValueError("Invalid instrument schema.")

        if set(self.instrument_schema) != set(self.instrument):
            raise ValueError("Instrument schema does not match.")

        if len(set(self.instrument_schema)) != len(
            self.instrument_schema
        ):
            raise ValueError("Duplicate instrument schema fields.")

        for key, value in self.instrument.items():

            if not key or len(key) > 50:
                raise ValueError("Invalid instrument field.")

            if not value or len(value) > 100:
                raise ValueError("Invalid instrument value.")

        return self


class WebhookResponse(BaseModel):

    received: bool
    event_id: str
    event_type: str
    duplicate: bool = False
    message: str