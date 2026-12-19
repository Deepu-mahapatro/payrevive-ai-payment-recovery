"""Provides Razorpay payment APIs with database persistence."""

from typing import Annotated
from typing import Literal

from fastapi import Depends, Query, status

from app.schemas.payment import PaymentListResponse

from app.services.transaction_query_service import (
    list_stored_payments,
)
from fastapi import (
    APIRouter,
    Depends,
    Path,
    status,
)

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_api_settings

from app.core.exceptions import (
    ServiceUnavailableError,
    PaymentMismatchError,
)

from app.db.session import get_db_session

from app.schemas.payment import (
    PaymentResponse,
    PaymentVerifyRequest,
    PaymentVerifyResponse,
)

from app.services.razorpay_service import (
    get_payment_async,
    verify_payment_async,
)

from app.services.razorpay_errors import (
    handle_razorpay_errors,
)


router = APIRouter(
    prefix="/payments",
    tags=["Payments"],
)


settings = get_api_settings()


DatabaseSession = Annotated[
    AsyncSession,
    Depends(get_db_session),
]


@router.get(
    "/{payment_id}",
    response_model=PaymentResponse,
    status_code=status.HTTP_200_OK,
)
async def get_payment(
    payment_id: Annotated[
        str,
        Path(pattern=r"^pay_[A-Za-z0-9]+$"),
    ],
    session: DatabaseSession,
) -> PaymentResponse:
    """Fetches and stores a Razorpay payment."""

    with handle_razorpay_errors("Get payment"):

        return await get_payment_async(
            session,
            payment_id,
        )


@router.post(
    "/verify",
    response_model=PaymentVerifyResponse,
    status_code=status.HTTP_200_OK,
)
async def verify_payment(
    request: PaymentVerifyRequest,
    session: DatabaseSession,
) -> PaymentVerifyResponse:
    """Verifies and stores a trusted test-mode payment."""

    if settings.app_environment not in {
        "development",
        "testing",
    }:

        raise ServiceUnavailableError(
            "Payment verification is not configured "
            "for production."
        )

    trusted_order_id = settings.test_verification_order_id

    if not trusted_order_id:

        raise ServiceUnavailableError(
            "Trusted verification order is not configured."
        )

    if request.razorpay_order_id != trusted_order_id:

        raise PaymentMismatchError(
            "Order does not match the trusted order."
        )

    with handle_razorpay_errors("Verify payment"):

        return await verify_payment_async(
            session,
            request,
            trusted_order_id,
        )
        
@router.get(
    "",
    response_model=PaymentListResponse,
    status_code=status.HTTP_200_OK,
    summary="List stored payments",
    description=(
        "Retrieves paginated payments directly from PostgreSQL "
        "with optional status and payment method filters."
    ),
)
async def get_stored_payments(
    payment_status: Literal[
        "created",
        "authorized",
        "captured",
        "failed",
        "refunded",
    ] | None = Query(
        default=None,
        alias="status",
        description="Filter payments by their current status.",
    ),
    method: str | None = Query(
        default=None,
        min_length=1,
        max_length=30,
        pattern=r"^[a-z][a-z0-9_]*$",
        description="Filter payments by payment method.",
    ),
    limit: int = Query(
        default=20,
        ge=1,
        le=100,
        description="Maximum number of payments to return.",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="Number of matching payments to skip.",
    ),
    session: AsyncSession = Depends(get_db_session),
) -> PaymentListResponse:
    """Returns stored payments with optional filtering."""

    return await list_stored_payments(
        session,
        status=payment_status,
        method=method,
        limit=limit,
        offset=offset,
    )