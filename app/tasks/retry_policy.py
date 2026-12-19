"""Define background task retry policies."""

from sqlalchemy.exc import (
    InterfaceError,
    OperationalError,
    TimeoutError as SQLAlchemyTimeoutError,
)


MAX_EXECUTION_ATTEMPTS = 5

MAX_DELIVERY_RETRIES = 20

EXECUTION_LOCK_TIMEOUT_SECONDS = 300

INITIAL_RETRY_DELAY_SECONDS = 30

MAX_RETRY_DELAY_SECONDS = 900

LOCK_RETRY_DELAY_SECONDS = 30


RETRYABLE_EXCEPTIONS = (
    OperationalError,
    InterfaceError,
    SQLAlchemyTimeoutError,
    ConnectionError,
    TimeoutError,
)


def is_retryable_error(error: Exception) -> bool:

    return isinstance(
        error,
        RETRYABLE_EXCEPTIONS,
    )


def calculate_retry_delay(attempt: int) -> int:

    exponent = min(
        max(attempt - 1, 0),
        10,
    )

    return min(
        INITIAL_RETRY_DELAY_SECONDS * (2 ** exponent),
        MAX_RETRY_DELAY_SECONDS,
    )