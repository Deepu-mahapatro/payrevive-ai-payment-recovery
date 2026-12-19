"""Provide protected read-only recovery decision APIs."""

from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    Path,
    Query,
    Response,
    status,
)

from app.core.config import get_api_settings

from app.core.exceptions import (
    ServiceUnavailableError,
)

from app.schemas.error import ErrorResponse

from app.schemas.recovery_query import (
    DecisionStatus,
    RecoveryHealthResponse,
    RecoveryDecisionListResponse,
    StoredRecoveryDecisionResponse,
    RecoveryExplanationResponse,
)

from app.services.recovery_query_service import (
    get_recovery_health,
    recovery_query_service,
)


settings = get_api_settings()


RecoveryActionFilter = Literal[
    "IMMEDIATE_RETRY",
    "DELAYED_RETRY",
    "REQUEST_REAUTHENTICATION",
    "REQUEST_CORRECTION",
    "NOTIFY_CUSTOMER",
    "ESCALATE_MERCHANT",
    "MANUAL_REVIEW",
    "STOP_RETRY",
]


def require_development_access() -> None:

    if settings.app_environment not in {
        "development",
        "testing",
    }:

        raise ServiceUnavailableError(
            "Recovery APIs require configured "
            "access controls."
        )


router = APIRouter(
    prefix="/recovery",
    tags=["Recovery"],
    dependencies=[
        Depends(require_development_access)
    ],
)


PaymentIdentifier = Annotated[
    str,
    Path(
        pattern=r"^pay_[A-Za-z0-9_-]{1,96}$",
        description="Razorpay payment identifier",
    ),
]


ERROR_RESPONSES = {
    404: {
        "model": ErrorResponse,
        "description": "Recovery decision not found",
    },
    422: {
        "model": ErrorResponse,
        "description": "Invalid request parameters",
    },
    503: {
        "model": ErrorResponse,
        "description": "Service unavailable",
    },
}


@router.get(
    "/health",
    response_model=RecoveryHealthResponse,
    status_code=status.HTTP_200_OK,
    responses={
        503: {
            "description": "Recovery service unavailable",
            "content": {
                "application/json": {
                    "schema": {
                        "anyOf": [
                            RecoveryHealthResponse.model_json_schema(),
                            ErrorResponse.model_json_schema(),
                        ]
                    }
                }
            },
        },
    },
)
async def recovery_health(
    response: Response,
) -> RecoveryHealthResponse:
    """Check recovery infrastructure availability."""

    response.headers["Cache-Control"] = "no-store"

    result = await get_recovery_health()

    if result.status == "unavailable":

        response.status_code = (
            status.HTTP_503_SERVICE_UNAVAILABLE
        )

    return result


@router.get(
    "/decisions",
    response_model=RecoveryDecisionListResponse,
    status_code=status.HTTP_200_OK,
    responses=ERROR_RESPONSES,
)
async def list_recovery_decisions(
    response: Response,
    decision_status: Annotated[
        DecisionStatus | None,
        Query(
            description="Filter by decision status"
        ),
    ] = None,
    selected_action: Annotated[
        RecoveryActionFilter | None,
        Query(
            description="Filter by selected action"
        ),
    ] = None,
    limit: Annotated[
        int,
        Query(ge=1, le=100),
    ] = 20,
    offset: Annotated[
        int,
        Query(ge=0),
    ] = 0,
) -> RecoveryDecisionListResponse:
    """Retrieve stored recovery decisions."""

    response.headers["Cache-Control"] = "no-store"

    return await recovery_query_service.list_decisions(
        offset=offset,
        limit=limit,
        decision_status=decision_status,
        selected_action=selected_action,
    )


@router.get(
    "/{payment_id}",
    response_model=StoredRecoveryDecisionResponse,
    status_code=status.HTTP_200_OK,
    responses=ERROR_RESPONSES,
)
async def get_recovery_decision(
    payment_id: PaymentIdentifier,
    response: Response,
) -> StoredRecoveryDecisionResponse:
    """Retrieve a persisted recovery decision."""

    response.headers["Cache-Control"] = "no-store"

    return await recovery_query_service.get_decision(
        payment_id=payment_id,
    )


@router.get(
    "/{payment_id}/explanation",
    response_model=RecoveryExplanationResponse,
    status_code=status.HTTP_200_OK,
    responses=ERROR_RESPONSES,
)
async def get_recovery_explanation(
    payment_id: PaymentIdentifier,
    response: Response,
) -> RecoveryExplanationResponse:
    """Retrieve the stored recovery decision explanation."""

    response.headers["Cache-Control"] = "no-store"

    return await recovery_query_service.get_explanation(
        payment_id=payment_id,
    )