"""Receives Razorpay webhooks and persists authenticated events."""

from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    Request,
    status,
)

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_api_settings

from app.core.exceptions import (
    WebhookPayloadTooLargeError,
)

from app.db.session import get_db_session

from app.schemas.webhook import WebhookResponse

from app.services.webhook_service import (
    verify_webhook_signature,
    process_webhook_event,
)


router = APIRouter(
    prefix="/webhooks",
    tags=["Webhooks"],
)


DatabaseSession = Annotated[
    AsyncSession,
    Depends(get_db_session),
]


@router.post(
    "/razorpay",
    response_model=WebhookResponse,
    status_code=status.HTTP_200_OK,
)
async def receive_razorpay_webhook(
    request: Request,
    session: DatabaseSession,
) -> WebhookResponse:
    """Receives, authenticates and processes a Razorpay event."""

    settings = get_api_settings()

    body = bytearray()

    # Enforce the body size limit while reading the request.
    async for chunk in request.stream():

        if (
            len(body) + len(chunk)
            > settings.webhook_max_body_size
        ):

            raise WebhookPayloadTooLargeError()

        body.extend(chunk)

    raw_body = bytes(body)

    signature = request.headers.get(
        "X-Razorpay-Signature"
    )

    event_id = request.headers.get(
        "X-Razorpay-Event-Id"
    )

    verify_webhook_signature(
        raw_body,
        signature,
    )

    return await process_webhook_event(
        session,
        raw_body,
        event_id,
    )