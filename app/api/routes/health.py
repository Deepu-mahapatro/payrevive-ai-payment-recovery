"""Health check endpoints for the backend."""

from fastapi import APIRouter, status

from app.core.config import get_api_settings


router = APIRouter(tags=["Health"])

settings = get_api_settings()


# Check whether the backend is running.
@router.get("/health", status_code=status.HTTP_200_OK)
async def health_check() -> dict[str, str]:
    return {
        "status": "healthy",
        "service": settings.app_name,
        "version": settings.app_version,
        "environment": settings.app_environment,
    }