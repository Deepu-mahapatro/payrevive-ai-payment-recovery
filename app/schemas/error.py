"""Standard error response schemas for API endpoints."""

from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    """Individual request validation error."""

    field: str
    message: str
    type: str


class ErrorResponse(BaseModel):
    """Standard response returned when an API request fails."""

    success: bool = False
    error_code: str
    message: str
    status_code: int
    path: str
    details: list[ErrorDetail] = Field(default_factory=list)