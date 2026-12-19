"""Request and response schemas for payments."""

from pydantic import BaseModel, ConfigDict, Field
from app.schemas.pagination import PaginationMetadata

# Validate payment verification requests.
class PaymentVerifyRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    razorpay_order_id: str = Field(
        pattern=r"^order_[A-Za-z0-9]+$"
    )

    razorpay_payment_id: str = Field(
        pattern=r"^pay_[A-Za-z0-9]+$"
    )

    razorpay_signature: str = Field(
        pattern=r"^[a-fA-F0-9]{64}$"
    )


# Structure payment details.
class PaymentResponse(BaseModel):

    payment_id: str
    order_id: str | None = None

    amount: int
    currency: str
    status: str
    method: str | None = None
    captured: bool

    error_code: str | None = None
    error_description: str | None = None
    error_source: str | None = None
    error_step: str | None = None
    error_reason: str | None = None

    created_at: int


# Structure payments associated with an order.
class OrderPaymentsResponse(BaseModel):

    order_id: str
    count: int
    items: list[PaymentResponse]


# Structure payment verification results.
class PaymentVerifyResponse(BaseModel):

    verified: bool
    order_id: str
    payment_id: str
    payment_status: str
    captured: bool
    message: str
    
class PaymentListResponse(BaseModel):
    """Returns stored payments with pagination information."""

    pagination: PaginationMetadata

    items: list[PaymentResponse]