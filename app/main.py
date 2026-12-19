"""Main entry point for the FastAPI application."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import (
    health,
    orders,
    payments,
    diagnosis,
    recovery,
    recovery_execution,
    recovery_feedback,
    webhooks,
)

from app.api.routes.analytics import (
    router as analytics_router,
)

from app.api.exception_handlers import (
    register_exception_handlers,
)

from app.core.config import get_api_settings

from app.core.logging_config import configure_logging

from app.cache.redis_client import (
    check_redis_connection,
    close_redis_connection,
)

from app.db.session import (
    check_database_connection,
    close_database_connection,
)


settings = get_api_settings()

configure_logging()

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage PostgreSQL and Redis connections."""

    app.state.redis_available = False

    try:

        # Verify PostgreSQL connectivity

        database_status = await check_database_connection()

        if database_status is False:

            raise RuntimeError(
                "Database connection failed."
            )

        logger.info(
            "Database connection established."
        )

        # Verify Redis connectivity

        if settings.redis_enabled:

            app.state.redis_available = (
                await check_redis_connection()
            )

            if app.state.redis_available:

                logger.info(
                    "Redis connection established."
                )

            else:

                logger.warning(
                    "Redis unavailable. Running in degraded mode."
                )

        else:

            logger.info(
                "Redis integration is disabled."
            )

        yield

    finally:

        # Close Redis connections

        try:

            await close_redis_connection()

            app.state.redis_available = False

            logger.info(
                "Redis connection closed."
            )

        finally:

            # Close PostgreSQL connections

            await close_database_connection()

            logger.info(
                "Database connection closed."
            )


# Initialize the FastAPI application

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    debug=settings.app_debug,
    lifespan=lifespan,
)


# Register centralized exception handlers

register_exception_handlers(app)


# Register health routes

app.include_router(
    health.router,
)


# Register order routes

app.include_router(
    orders.router,
    prefix=settings.api_prefix,
)


# Register payment routes

app.include_router(
    payments.router,
    prefix=settings.api_prefix,
)


# Register diagnosis routes

app.include_router(
    diagnosis.router,
    prefix=settings.api_prefix,
)


# Register recovery execution routes

app.include_router(
    recovery_execution.router,
    prefix=settings.api_prefix,
)


# Register recovery feedback routes

app.include_router(
    recovery_feedback.router,
    prefix=settings.api_prefix,
)


# Register recovery decision routes

app.include_router(
    recovery.router,
    prefix=settings.api_prefix,
)


# Register webhook routes

app.include_router(
    webhooks.router,
    prefix=settings.api_prefix,
)

app.include_router(
    analytics_router,
    prefix=settings.api_prefix,
)