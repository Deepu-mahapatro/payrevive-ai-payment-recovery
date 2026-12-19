"""Read-only REST APIs for recovery outcomes and feedback."""

from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Path,
    Query,
    Response,
)

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_api_settings

from app.db.session import get_db_session

from app.schemas.recovery_outcome_tracking import (
    RecoveryOutcomeTrackingResult,
)

from app.schemas.recovery_feedback_query import (
    RecoveryFeedbackResponse,
    RecoveryFeedbackListResponse,
    RecoveryFeedbackHealthResponse,
)

from app.services.recovery_feedback_query_service import (
    recovery_feedback_query_service,
)


def require_feedback_api_environment() -> None:

    settings = get_api_settings()

    if settings.app_environment not in {
        "development",
        "testing",
    }:

        raise HTTPException(
            status_code=403,
            detail=(
                "Recovery feedback API is not approved "
                "for production."
            ),
        )


router = APIRouter(
    prefix="/recovery",
    tags=["Recovery Feedback"],
    dependencies=[
        Depends(require_feedback_api_environment),
    ],
)


DatabaseSession = Annotated[
    AsyncSession,
    Depends(get_db_session),
]


PaymentIdentifier = Annotated[
    str,
    Path(
        pattern=r"^pay_[A-Za-z0-9_-]{1,96}$",
        max_length=100,
        description="External payment identifier",
    ),
]


def prevent_response_caching(
    response: Response,
) -> None:

    response.headers["Cache-Control"] = "no-store"


@router.get(
    "/feedback/health",
    response_model=RecoveryFeedbackHealthResponse,
    summary="Check recovery feedback subsystem health",
)
async def recovery_feedback_health(
    response: Response,
) -> RecoveryFeedbackHealthResponse:

    prevent_response_caching(response)

    result = await recovery_feedback_query_service.health()

    if result.status == "unavailable":

        response.status_code = 503

    return result


@router.get(
    "/feedback",
    response_model=RecoveryFeedbackListResponse,
    summary="List permanent recovery feedback records",
)
async def list_recovery_feedback(
    response: Response,
    session: DatabaseSession,
    limit: Annotated[
        int,
        Query(ge=1, le=100),
    ] = 20,
    offset: Annotated[
        int,
        Query(ge=0, le=100000),
    ] = 0,
    outcome_status: Annotated[
        Literal["BLOCKED", "STOPPED"] | None,
        Query(),
    ] = None,
) -> RecoveryFeedbackListResponse:

    prevent_response_caching(response)

    return await recovery_feedback_query_service.list_feedback(
        session,
        limit=limit,
        offset=offset,
        outcome_status=outcome_status,
    )


@router.get(
    "/feedback/{payment_id}",
    response_model=RecoveryFeedbackResponse,
    summary="Retrieve stored recovery feedback",
)
async def get_recovery_feedback(
    payment_id: PaymentIdentifier,
    response: Response,
) -> RecoveryFeedbackResponse:

    prevent_response_caching(response)

    return await recovery_feedback_query_service.get_feedback(
        payment_id=payment_id,
    )


@router.get(
    "/outcomes/{payment_id}",
    response_model=RecoveryOutcomeTrackingResult,
    summary="Retrieve stored recovery outcome",
)
async def get_recovery_outcome(
    payment_id: PaymentIdentifier,
    response: Response,
    session: DatabaseSession,
) -> RecoveryOutcomeTrackingResult:

    prevent_response_caching(response)

    return await recovery_feedback_query_service.get_outcome(
        session,
        payment_id=payment_id,
    )