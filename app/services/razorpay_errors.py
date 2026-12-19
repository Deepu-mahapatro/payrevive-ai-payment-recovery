"""Converts Razorpay errors into application exceptions."""

from contextlib import contextmanager
from collections.abc import Iterator

from razorpay.errors import (
    BadRequestError,
    GatewayError,
    SignatureVerificationError,
)

from requests.exceptions import RequestException, Timeout

from app.core.exceptions import (
    InvalidRequestError,
    PaymentSignatureError,
    PaymentGatewayError,
    PaymentGatewayTimeoutError,
)


@contextmanager
def handle_razorpay_errors(
    rejection_message: str = "Request rejected by Razorpay.",
) -> Iterator[None]:

    try:
        yield

    except SignatureVerificationError as exc:
        raise PaymentSignatureError() from exc

    except BadRequestError as exc:
        raise InvalidRequestError(
            rejection_message
        ) from exc

    except Timeout as exc:
        raise PaymentGatewayTimeoutError() from exc

    except (GatewayError, RequestException) as exc:
        raise PaymentGatewayError() from exc