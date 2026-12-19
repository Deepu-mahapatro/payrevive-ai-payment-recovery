"""Provides Razorpay order APIs with database persistence."""

from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    Path,
    status,
)

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db_session
from typing import Literal

from fastapi import Depends, Query, status

from app.schemas.order import OrderListResponse

from app.services.transaction_query_service import (
    list_stored_orders,
)
from app.schemas.order import (
    OrderCreateRequest,
    OrderResponse,
)

from app.schemas.payment import OrderPaymentsResponse

from app.services.razorpay_service import (
    create_order_async,
    get_order_async,
    get_order_payments_async,
)

from app.services.razorpay_errors import (
    handle_razorpay_errors,
)


router = APIRouter(
    prefix="/orders",
    tags=["Orders"],
)


DatabaseSession = Annotated[
    AsyncSession,
    Depends(get_db_session),
]


@router.post(
    "",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_order(
    request: OrderCreateRequest,
    session: DatabaseSession,
) -> OrderResponse:
    """Creates and stores a Razorpay order."""

    with handle_razorpay_errors("Create order"):

        return await create_order_async(
            session,
            request,
        )


@router.get(
    "/{order_id}",
    response_model=OrderResponse,
    status_code=status.HTTP_200_OK,
)
async def get_order(
    order_id: Annotated[
        str,
        Path(pattern=r"^order_[A-Za-z0-9]+$"),
    ],
    session: DatabaseSession,
) -> OrderResponse:
    """Fetches and synchronizes a Razorpay order."""

    with handle_razorpay_errors("Get order"):

        return await get_order_async(
            session,
            order_id,
        )


@router.get(
    "/{order_id}/payments",
    response_model=OrderPaymentsResponse,
    status_code=status.HTTP_200_OK,
)
async def get_order_payments(
    order_id: Annotated[
        str,
        Path(pattern=r"^order_[A-Za-z0-9]+$"),
    ],
    session: DatabaseSession,
) -> OrderPaymentsResponse:
    """Fetches and stores payment attempts for an order."""

    with handle_razorpay_errors("Get order payments"):

        return await get_order_payments_async(
            session,
            order_id,
        )
        
@router.get(
    "",
    response_model=OrderListResponse,
    status_code=status.HTTP_200_OK,
    summary="List stored orders",
    description=(
        "Retrieves paginated orders directly from PostgreSQL "
        "without contacting Razorpay."
    ),
)
async def get_stored_orders(
    order_status: Literal[
        "created",
        "attempted",
        "paid",
    ] | None = Query(
        default=None,
        alias="status",
        description="Filter orders by their payment status.",
    ),
    limit: int = Query(
        default=20,
        ge=1,
        le=100,
        description="Maximum number of orders to return.",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="Number of matching orders to skip.",
    ),
    session: AsyncSession = Depends(get_db_session),
) -> OrderListResponse:
    """Returns stored orders with optional filtering."""

    return await list_stored_orders(
        session,
        status=order_status,
        limit=limit,
        offset=offset,
    )