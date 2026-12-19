"""Provide read-only payment diagnosis APIs."""

from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    Path,
    Query,
    Response,
    status,
)

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_api_settings

from app.core.exceptions import ServiceUnavailableError

from app.db.session import get_db_session

from app.schemas.diagnosis import (
    DiagnosisHealthResponse,
    DiagnosisStatus,
    ExplanationResponse,
    PredictionListResponse,
    PredictionResponse,
)

from app.schemas.error import ErrorResponse

from app.services.prediction_query_service import (
    get_diagnosis_health,
    prediction_query_service,
)


settings = get_api_settings()


def require_development_access() -> None:

    if settings.app_environment not in {
        "development",
        "testing",
    }:

        raise ServiceUnavailableError(
            "Diagnosis APIs require configured access controls."
        )


router = APIRouter(
    prefix="/diagnosis",
    tags=["Diagnosis"],
    dependencies=[
        Depends(require_development_access)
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
        description="Razorpay payment identifier",
    ),
]


ERROR_RESPONSES = {
    404: {
        "model": ErrorResponse,
        "description": "Payment or diagnosis not found",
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
    response_model=DiagnosisHealthResponse,
    status_code=status.HTTP_200_OK,
    responses={
        503: {
            "model": DiagnosisHealthResponse,
            "description": "Diagnosis database unavailable",
        },
    },
)
async def diagnosis_health(
    session: DatabaseSession,
    response: Response,
) -> DiagnosisHealthResponse:
    """Check diagnosis infrastructure availability."""

    result = await get_diagnosis_health(session)

    if result.status == "unavailable":

        response.status_code = (
            status.HTTP_503_SERVICE_UNAVAILABLE
        )

    return result


@router.get(
    "/predictions",
    response_model=PredictionListResponse,
    status_code=status.HTTP_200_OK,
    responses=ERROR_RESPONSES,
)
async def list_predictions(
    session: DatabaseSession,
    diagnosis_status: Annotated[
        DiagnosisStatus | None,
        Query(
            description="Filter by diagnosis status"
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
) -> PredictionListResponse:
    """Retrieve stored diagnoses with pagination."""

    return await prediction_query_service.list_predictions(
        session,
        diagnosis_status=diagnosis_status,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{payment_id}",
    response_model=PredictionResponse,
    status_code=status.HTTP_200_OK,
    responses=ERROR_RESPONSES,
)
async def get_prediction(
    payment_id: PaymentIdentifier,
    session: DatabaseSession,
) -> PredictionResponse:
    """Retrieve a persisted payment diagnosis."""

    return await prediction_query_service.get_prediction(
        session,
        payment_id=payment_id,
    )


@router.get(
    "/{payment_id}/explanation",
    response_model=ExplanationResponse,
    status_code=status.HTTP_200_OK,
    responses=ERROR_RESPONSES,
)
async def get_explanation(
    payment_id: PaymentIdentifier,
    session: DatabaseSession,
) -> ExplanationResponse:
    """Retrieve the stored SHAP explanation."""

    return await prediction_query_service.get_explanation(
        session,
        payment_id=payment_id,
    )