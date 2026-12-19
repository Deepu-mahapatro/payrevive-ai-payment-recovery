"""Centralized exception handling for API requests."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.core.exceptions import APIError
from app.schemas.error import ErrorDetail, ErrorResponse


logger = logging.getLogger(__name__)


# Build a standardized error response.
def build_error_response(
    request: Request,
    status_code: int,
    error_code: str,
    message: str,
    details: list[ErrorDetail] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:

    # Log error metadata without sensitive request data.
    log_level = (
        logging.ERROR
        if status_code >= 500
        else logging.WARNING
    )

    logger.log(
        log_level,
        "API request failed | method=%s | status=%s | code=%s",
        request.method,
        status_code,
        error_code,
    )

    response = ErrorResponse(
        success=False,
        error_code=error_code,
        message=message,
        status_code=status_code,
        path=request.url.path,
        details=details or [],
    )

    return JSONResponse(
        status_code=status_code,
        content=response.model_dump(mode="json"),
        headers=headers,
    )

# Handle custom application API exceptions.
async def api_exception_handler(
    request: Request,
    exc: APIError,
) -> JSONResponse:

    return build_error_response(
        request=request,
        status_code=exc.status_code,
        error_code=exc.error_code,
        message=exc.message,
    )


# Handle Pydantic request validation errors.
async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:

    details = []

    for error in exc.errors():

        field = ".".join(
            str(location)
            for location in error["loc"]
        )

        details.append(
            ErrorDetail(
                field=field,
                message=error["msg"],
                type=error["type"],
            )
        )

    return build_error_response(
        request=request,
        status_code=422,
        error_code="VALIDATION_ERROR",
        message="Request validation failed.",
        details=details,
    )


# Handle standard HTTP exceptions.
async def http_exception_handler(
    request: Request,
    exc: HTTPException,
) -> JSONResponse:

    error_codes = {
        400: "BAD_REQUEST",
        401: "UNAUTHORIZED",
        403: "FORBIDDEN",
        404: "RESOURCE_NOT_FOUND",
        405: "METHOD_NOT_ALLOWED",
        409: "RESOURCE_CONFLICT",
        422: "VALIDATION_ERROR",
        429: "RATE_LIMIT_EXCEEDED",
        500: "INTERNAL_ERROR",
        502: "PAYMENT_GATEWAY_ERROR",
        503: "SERVICE_UNAVAILABLE",
        504: "PAYMENT_GATEWAY_TIMEOUT",
    }

    error_code = error_codes.get(
        exc.status_code,
        "HTTP_ERROR",
    )

    message = (
        exc.detail
        if isinstance(exc.detail, str)
        else "HTTP request failed."
    )

    return build_error_response(
        request=request,
        status_code=exc.status_code,
        error_code=error_code,
        message=message,
        headers=exc.headers,
    )


# Handle unexpected application errors.
async def unexpected_exception_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:

    logger.error(
        "Unexpected API error: method=%s exception=%s",
        request.method,
        type(exc).__name__,
    )

    return build_error_response(
        request=request,
        status_code=500,
        error_code="INTERNAL_ERROR",
        message="An internal server error occurred.",
    )


# Register all exception handlers with FastAPI.
def register_exception_handlers(app: FastAPI) -> None:

    app.add_exception_handler(
        APIError,
        api_exception_handler,
    )

    app.add_exception_handler(
        RequestValidationError,
        validation_exception_handler,
    )

    app.add_exception_handler(
        HTTPException,
        http_exception_handler,
    )

    app.add_exception_handler(
        Exception,
        unexpected_exception_handler,
    )