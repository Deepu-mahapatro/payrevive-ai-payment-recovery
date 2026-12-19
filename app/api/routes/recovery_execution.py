"""Expose protected recovery execution endpoints."""

from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Path,
    Query,
    Response,
)

from pydantic import ValidationError

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_api_settings

from app.db.session import get_db_session

from app.schemas.execution_eligibility import (
    ExecutionEligibilityResult,
)

from app.schemas.recovery_execution_query import (
    RecoveryExecutionHealthResponse,
    RecoveryExecutionListResponse,
    RecoveryExecutionSimulationBody,
)

from app.schemas.recovery_execution_result import (
    RecoveryExecutionResult,
)

from app.services.recovery_execution_query_service import (
    recovery_execution_query_service,
)


def require_execution_api_environment() -> None:

    settings = get_api_settings()

    if settings.app_environment not in {
        "development",
        "testing",
    }:

        raise HTTPException(
            status_code=403,
            detail=(
                "Recovery execution API is not approved "
                "for production."
            ),
        )


router = APIRouter(
    prefix="/recovery",
    tags=["Recovery Execution"],
    dependencies=[
        Depends(require_execution_api_environment)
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
    "/execution/health",
    response_model=RecoveryExecutionHealthResponse,
    summary="Check recovery execution subsystem health",
)
async def recovery_execution_health(
    response: Response,
) -> RecoveryExecutionHealthResponse:

    prevent_response_caching(response)

    result = (
        await recovery_execution_query_service.health()
    )

    if result.status == "unavailable":
        response.status_code = 503

    return result


@router.get(
    "/executions",
    response_model=RecoveryExecutionListResponse,
    summary="List permanent recovery execution records",
)
async def list_recovery_executions(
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
    execution_status: Annotated[
        Literal["BLOCKED", "STOPPED"] | None,
        Query(),
    ] = None,
) -> RecoveryExecutionListResponse:

    prevent_response_caching(response)

    return await (
        recovery_execution_query_service.list_executions(
            session,
            limit=limit,
            offset=offset,
            execution_status=execution_status,
        )
    )


@router.get(
    "/executions/{payment_id}",
    response_model=RecoveryExecutionResult,
    summary="Retrieve permanent recovery execution details",
)
async def get_recovery_execution(
    payment_id: PaymentIdentifier,
    response: Response,
    session: DatabaseSession,
) -> RecoveryExecutionResult:

    prevent_response_caching(response)

    return await (
        recovery_execution_query_service.get_execution(
            session,
            payment_id=payment_id,
        )
    )


@router.get(
    "/executions/{payment_id}/eligibility",
    response_model=ExecutionEligibilityResult,
    summary="Retrieve stored recovery execution eligibility",
)
async def get_recovery_execution_eligibility(
    payment_id: PaymentIdentifier,
    response: Response,
    session: DatabaseSession,
) -> ExecutionEligibilityResult:

    prevent_response_caching(response)

    return await (
        recovery_execution_query_service.get_eligibility(
            session,
            payment_id=payment_id,
        )
    )


@router.post(
    "/execution/simulate",
    response_model=RecoveryExecutionResult,
    summary="Run a controlled recovery simulation",
    description=(
        "Simulates recovery using controlled identifiers. "
        "Does not execute real payments, contact customers, "
        "or create real payment links."
    ),
)
async def simulate_recovery_execution(
    body: RecoveryExecutionSimulationBody,
    response: Response,
) -> RecoveryExecutionResult:

    prevent_response_caching(response)

    try:

        return recovery_execution_query_service.simulate(
            body
        )

    except ValidationError:

        raise HTTPException(
            status_code=422,
            detail="Invalid controlled simulation request.",
        ) from None