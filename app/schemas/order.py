"""Request and response schemas for orders."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from app.schemas.pagination import PaginationMetadata

# Validate order creation requests.
class OrderCreateRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    amount: int = Field(
        gt=0,
        strict=True,
        description="Order amount in paise",
        examples=[50000],
    )

    currency: Literal["INR"] = "INR"


# Structure order details.
class OrderResponse(BaseModel):

    order_id: str
    amount: int
    amount_paid: int
    amount_due: int
    currency: str
    receipt: str | None = None
    status: str
    attempts: int
    created_at: int
    
class OrderListResponse(BaseModel):
    """Returns stored orders with pagination information."""

    pagination: PaginationMetadata

    items: list[OrderResponse]