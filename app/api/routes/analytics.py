"""Read-only analytics and reporting REST endpoints."""

import logging

from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
    status,
)

from pydantic import ValidationError

from app.core.config import get_api_settings

from app.core.analytics_policy import analytics_policy

from app.schemas.analytics import (
    AnalyticsRequest,
    AnalyticsDateRange,
)

from app.schemas.analytics_api import (
    AnalyticsDashboardAPIResponse,
)

from app.services.analytics_dashboard_service import (
    analytics_dashboard_service,
)

from app.services.cached_analytics_service import (
    cached_analytics_service,
)

settings = get_api_settings()

logger = logging.getLogger(__name__)


router = APIRouter(
    prefix="/analytics",
    tags=["Analytics and Reporting"],
)


AnalyticsInterval = Literal[
    "day",
    "week",
    "month",
]


AnalyticsReportType = Literal[
    "overview",
    "payments",
    "revenue",
    "failures",
    "predictions",
    "recovery_decisions",
    "recovery_executions",
    "recovery_outcomes",
    "feedback",
    "learning",
]


AnalyticsReportFormat = Literal[
    "json",
    "csv",
]

def ensure_analytics_access():

    if settings.app_environment not in {
        "development",
        "testing",
    }:

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Analytics access is unavailable "
                "in this environment."
            ),
        )

def build_analytics_request(
    *,
    start: datetime | None,
    end: datetime | None,
    currency: str,
    interval: str,
    report_type: str = "overview",
    report_format: str = "json",
) -> AnalyticsRequest:

    if (start is None) != (end is None):

        raise HTTPException(
            status_code=422,
            detail=(
                "Both start and end must be supplied "
                "together."
            ),
        )

    if start is None and end is None:

        now = datetime.now(timezone.utc)

        # Normalize default reporting windows to
        # minute boundaries for reusable cache keys.
        end = now.replace(
            second=0,
            microsecond=0,
        )

        start = end - timedelta(
            days=analytics_policy.default_report_days
        )

    try:

        return AnalyticsRequest(
            date_range=AnalyticsDateRange(
                start=start,
                end=end,
            ),
            currency=currency,
            interval=interval,
            report_type=report_type,
            report_format=report_format,
        )

    except (ValidationError, ValueError):

        raise HTTPException(
            status_code=422,
            detail=(
                "Invalid analytics request. "
                "Use timezone-aware dates, "
                "a valid date range and supported filters."
            ),
        ) from None


@router.get(
    "/dashboard",
    response_model=AnalyticsDashboardAPIResponse,
    dependencies=[
        Depends(ensure_analytics_access)
    ],
    summary="Get unified analytics dashboard",
)
async def get_analytics_dashboard(
    response: Response,

    start: Annotated[
        datetime | None,
        Query(
            description="Inclusive reporting start timestamp."
        ),
    ] = None,

    end: Annotated[
        datetime | None,
        Query(
            description="Exclusive reporting end timestamp."
        ),
    ] = None,

    currency: Literal["INR"] = "INR",

    interval: AnalyticsInterval = "day",

    use_cache: bool = True,
):

    request = build_analytics_request(
        start=start,
        end=end,
        currency=currency,
        interval=interval,
    )

    try:

        result = await analytics_dashboard_service.get_dashboard(
            request=request,
            use_cache=use_cache,
        )

    except Exception:

        logger.exception(
            "Analytics dashboard generation failed."
        )

        raise HTTPException(
            status_code=503,
            detail="Analytics dashboard is temporarily unavailable.",
        ) from None

    response.headers[
        "X-Analytics-Source"
    ] = result.served_from

    response.headers[
        "Cache-Control"
    ] = "no-store"

    return result


@router.get(
    "/reports",
    dependencies=[
        Depends(ensure_analytics_access)
    ],
    summary="Generate analytics report",
    responses={
        200: {
            "description": "Analytics report",
            "content": {
                "application/json": {},
                "text/csv": {},
            },
        },
        403: {
            "description": "Access restricted"
        },
        422: {
            "description": "Invalid report parameters"
        },
        503: {
            "description": "Analytics temporarily unavailable"
        },
    },
)
async def get_analytics_report(

    start: Annotated[
        datetime | None,
        Query(
            description="Inclusive reporting start timestamp."
        ),
    ] = None,

    end: Annotated[
        datetime | None,
        Query(
            description="Exclusive reporting end timestamp."
        ),
    ] = None,

    currency: Literal["INR"] = "INR",

    interval: AnalyticsInterval = "day",

    report_type: AnalyticsReportType = "overview",

    report_format: AnalyticsReportFormat = "json",

    use_cache: bool = True,
):

    request = build_analytics_request(
        start=start,
        end=end,
        currency=currency,
        interval=interval,
        report_type=report_type,
        report_format=report_format,
    )

    try:

        result = await cached_analytics_service.get_report(
            request=request,
            use_cache=use_cache,
        )

        report = result.data

    except Exception:

        logger.exception(
            "Analytics report generation failed."
        )

        raise HTTPException(
            status_code=503,
            detail="Analytics report is temporarily unavailable.",
        ) from None

    headers = {
        "X-Analytics-Source": result.served_from,
        "Cache-Control": "no-store",
    }

    if report.report_format == "csv":

        headers["Content-Disposition"] = (
            f'attachment; filename="{report.filename}"'
        )

    return Response(
        content=report.content,
        media_type=report.content_type,
        headers=headers,
    )