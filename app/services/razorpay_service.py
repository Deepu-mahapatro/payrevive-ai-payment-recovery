"""Handles Razorpay operations and structures API responses."""

from typing import Any
from app.core.exceptions import PaymentMismatchError
from contextlib import asynccontextmanager
from app.db.models import Payment

from app.repositories import PaymentRepository

from app.services.razorpay_mapper import (
    RazorpayPaymentData,
    map_razorpay_payment,
)

from app.core.exceptions import (
    PaymentDataConflictError,
    RazorpayDataMappingError,
)

from pydantic import ValidationError

from starlette.concurrency import run_in_threadpool
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Order
from app.repositories import OrderRepository

from app.services.razorpay_mapper import (
    map_razorpay_order,
)

from app.schemas.order import (
    OrderCreateRequest,
    OrderResponse,
)

from app.schemas.payment import (
    PaymentResponse,
    OrderPaymentsResponse,
    PaymentVerifyRequest,
    PaymentVerifyResponse,
)

from app.core.exceptions import (
    DatabasePersistenceError,
    OrderDataConflictError,
)
from razorpay_integration.client import client
from razorpay_integration.create_order import (
    create_order as razorpay_create_order,
)
from razorpay_integration.fetch_payment import (
    fetch_payment as razorpay_fetch_payment,
)
from razorpay_integration.verify_payment import (
    verify_payment as razorpay_verify_payment,
)

from app.schemas.order import (
    OrderCreateRequest,
    OrderResponse,
)

from app.schemas.payment import (
    PaymentResponse,
    OrderPaymentsResponse,
    PaymentVerifyRequest,
    PaymentVerifyResponse,
)

from starlette.concurrency import run_in_threadpool

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Order, Payment

from app.core.exceptions import (
    DatabasePersistenceError,
    OrderDataConflictError,
    PaymentDataConflictError,
    RazorpayDataMappingError,
)


# Convert Razorpay order data into an API response.
def _map_order(order: dict[str, Any]) -> OrderResponse:

    return OrderResponse(
        order_id=order["id"],
        amount=order["amount"],
        amount_paid=order["amount_paid"],
        amount_due=order["amount_due"],
        currency=order["currency"],
        receipt=order.get("receipt"),
        status=order["status"],
        attempts=order["attempts"],
        created_at=order["created_at"],
    )


# Convert Razorpay payment data into an API response.
def _map_payment(payment: dict[str, Any]) -> PaymentResponse:

    return PaymentResponse(
        payment_id=payment["id"],
        order_id=payment.get("order_id"),
        amount=payment["amount"],
        currency=payment["currency"],
        status=payment["status"],
        method=payment.get("method"),
        captured=payment["captured"],
        error_code=payment.get("error_code"),
        error_description=payment.get("error_description"),
        error_source=payment.get("error_source"),
        error_step=payment.get("error_step"),
        error_reason=payment.get("error_reason"),
        created_at=payment["created_at"],
    )


# Create a new Razorpay order.
def create_order(request: OrderCreateRequest) -> OrderResponse:

    order = razorpay_create_order(
        amount_paise=request.amount,
        currency=request.currency,
    )

    return _map_order(order)


# Retrieve order details.
def get_order(order_id: str) -> OrderResponse:

    if not order_id.startswith("order_"):
        raise ValueError("Invalid Razorpay order ID.")

    order = client.order.fetch(order_id)

    return _map_order(order)


# Retrieve payments associated with an order.
def get_order_payments(order_id: str) -> OrderPaymentsResponse:

    if not order_id.startswith("order_"):
        raise ValueError("Invalid Razorpay order ID.")

    response = client.order.payments(order_id)

    payments = [
        _map_payment(payment)
        for payment in response["items"]
    ]

    return OrderPaymentsResponse(
        order_id=order_id,
        count=len(payments),
        items=payments,
    )


# Retrieve individual payment details.
def get_payment(payment_id: str) -> PaymentResponse:

    payment = razorpay_fetch_payment(payment_id)

    return _map_payment(payment)


# Verify the signature against a trusted order ID.
def verify_payment(
    request: PaymentVerifyRequest,
    trusted_order_id: str,
) -> PaymentVerifyResponse:

    if request.razorpay_order_id != trusted_order_id:
        raise PaymentMismatchError()

    payment = razorpay_verify_payment(
        order_id=trusted_order_id,
        payment_id=request.razorpay_payment_id,
        signature=request.razorpay_signature,
    )

    # Retrieve the associated order.
    order = get_order(trusted_order_id)

    # Validate payment amount and currency.
    if payment["amount"] != order.amount:
        raise PaymentMismatchError()

    if payment["currency"] != order.currency:
        raise PaymentMismatchError()

    # Check whether the payment is captured.
    captured = (
        payment["status"] == "captured"
        and payment["captured"] is True
    )

    message = (
        "Payment verified and captured successfully."
        if captured
        else "Signature verified. Payment is not captured."
    )

    return PaymentVerifyResponse(
        verified=True,
        order_id=trusted_order_id,
        payment_id=payment["id"],
        payment_status=payment["status"],
        captured=captured,
        message=message,
    )
    
async def persist_razorpay_order(
    session: AsyncSession,
    raw_order: dict[str, Any],
) -> Order:
    """Maps and persists a Razorpay order within a transaction."""

    order_data = map_razorpay_order(raw_order)

    repository = OrderRepository(session)

    try:

        return await repository.upsert(
            **order_data
        )

    except SQLAlchemyError:

        raise DatabasePersistenceError(
            "Unable to persist Razorpay order information."
        ) from None


async def synchronize_razorpay_order(
    session: AsyncSession,
    razorpay_order_id: str,
) -> Order:
    """Fetches an existing Razorpay order and persists it."""

    if not razorpay_order_id.startswith("order_"):
        raise ValueError(
            "Invalid Razorpay order identifier."
        )

    # Run the synchronous SDK outside the event loop.
    raw_order = await run_in_threadpool(
        client.order.fetch,
        razorpay_order_id,
    )

    if raw_order.get("id") != razorpay_order_id:
        raise OrderDataConflictError(
            "Razorpay returned an unexpected order ID."
        )

    return await persist_razorpay_order(
        session,
        raw_order,
    )
    
async def persist_razorpay_payment(
    session: AsyncSession,
    raw_payment: dict[str, Any],
    raw_order: dict[str, Any] | None = None,
) -> Payment:
    """Persists payment data and its associated order."""

    try:

        payment_data = RazorpayPaymentData.model_validate(
            raw_payment
        )

    except ValidationError:

        raise RazorpayDataMappingError(
            "Invalid Razorpay payment information."
        ) from None

    order_repository = OrderRepository(session)

    payment_repository = PaymentRepository(session)

    internal_order_id = None

    try:

        if payment_data.order_id is not None:

            if raw_order is not None:

                if (
                    raw_order.get("id")
                    != payment_data.order_id
                ):
                    raise PaymentDataConflictError(
                        "Payment and order identifiers "
                        "do not match."
                    )

                order = await persist_razorpay_order(
                    session,
                    raw_order,
                )

            else:

                order = (
                    await order_repository.get_by_razorpay_id(
                        payment_data.order_id
                    )
                )

            if order is None:

                raise PaymentDataConflictError(
                    "Associated Razorpay order "
                    "could not be resolved."
                )

            if order.currency != payment_data.currency:

                raise PaymentDataConflictError(
                    "Payment and order currencies "
                    "do not match."
                )

            # Permit partial payments but reject payments
            # exceeding the original order amount.
            if payment_data.amount > order.amount:

                raise PaymentDataConflictError(
                    "Payment amount exceeds the order amount."
                )

            internal_order_id = order.id

        elif raw_order is not None:

            raise PaymentDataConflictError(
                "An order was supplied for an "
                "order-independent payment."
            )

        mapped_payment = map_razorpay_payment(
            raw_payment,
            order_id=internal_order_id,
        )

        saved = await payment_repository.upsert(
            **mapped_payment
        )
        # Retain only Test evidence for linked orders. Never interrupt payment ingestion.
        try:
            from app.features.payrevive_test_history import capture
            await run_in_threadpool(capture, raw_payment, saved.razorpay_payment_id, saved.amount)
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning("Test evidence skipped (%s)", type(exc).__name__)

        # Sync/checkout may arrive before the webhook. Share its idempotency key.
        if saved.status == "failed":
            from app.services.outbox_service import outbox_service
            await outbox_service.enqueue_payment_failure(
                session, payment_id=saved.razorpay_payment_id, event_id="gateway_sync"
            )
        return saved

    except SQLAlchemyError:

        raise DatabasePersistenceError(
            "Unable to persist Razorpay payment information."
        ) from None


async def synchronize_razorpay_payment(
    session: AsyncSession,
    razorpay_payment_id: str,
) -> Payment:
    """Fetches and persists a Razorpay payment and order."""

    if not razorpay_payment_id.startswith("pay_"):

        raise ValueError(
            "Invalid Razorpay payment identifier."
        )

    # Fetch gateway information before database operations.
    raw_payment = await run_in_threadpool(
        client.payment.fetch,
        razorpay_payment_id,
    )

    if raw_payment.get("id") != razorpay_payment_id:

        raise PaymentDataConflictError(
            "Razorpay returned an unexpected payment ID."
        )

    try:

        payment_data = RazorpayPaymentData.model_validate(
            raw_payment
        )

    except ValidationError:

        raise RazorpayDataMappingError(
            "Invalid Razorpay payment information."
        ) from None

    raw_order = None

    if payment_data.order_id is not None:

        raw_order = await run_in_threadpool(
            client.order.fetch,
            payment_data.order_id,
        )

    return await persist_razorpay_payment(
        session,
        raw_payment,
        raw_order,
    )
    
@asynccontextmanager
async def database_transaction(
    session: AsyncSession,
):
    """Commits successful operations and rolls back failures."""

    try:

        async with session.begin():

            yield

    except SQLAlchemyError:

        raise DatabasePersistenceError(
            "Database transaction could not be completed."
        ) from None


def build_order_response(
    order: Order,
) -> OrderResponse:
    """Converts a stored order into the existing API response."""

    return OrderResponse(
        order_id=order.razorpay_order_id,
        amount=order.amount,
        amount_paid=order.amount_paid,
        amount_due=order.amount_due,
        currency=order.currency,
        receipt=order.receipt,
        status=order.status,
        attempts=order.attempts,
        created_at=int(
            order.razorpay_created_at.timestamp()
        ),
    )


def build_payment_response(
    payment: Payment,
    razorpay_order_id: str | None,
) -> PaymentResponse:
    """Converts a stored payment into the existing API response."""

    return PaymentResponse(
        payment_id=payment.razorpay_payment_id,
        order_id=razorpay_order_id,
        amount=payment.amount,
        currency=payment.currency,
        status=payment.status,
        method=payment.method,
        captured=payment.captured,
        error_code=payment.error_code,
        error_description=payment.error_description,
        error_source=payment.error_source,
        error_step=payment.error_step,
        error_reason=payment.error_reason,
        created_at=int(
            payment.razorpay_created_at.timestamp()
        ),
    )


async def create_order_async(
    session: AsyncSession,
    request: OrderCreateRequest,
) -> OrderResponse:
    """Creates a Razorpay order and permanently stores it."""

    # Reuse the existing synchronous order service.
    gateway_order = await run_in_threadpool(
        create_order,
        request,
    )

    raw_order = gateway_order.model_dump()

    # Convert the existing response back into mapper input.
    raw_order["id"] = raw_order.pop("order_id")

    if (
        raw_order["amount"] != request.amount
        or raw_order["currency"] != request.currency
    ):

        raise OrderDataConflictError(
            "Created order does not match the request."
        )

    async with database_transaction(session):

        order = await persist_razorpay_order(
            session,
            raw_order,
        )

        response = build_order_response(order)

    return response


async def get_order_async(
    session: AsyncSession,
    razorpay_order_id: str,
) -> OrderResponse:
    """Fetches and synchronizes an existing Razorpay order."""

    raw_order = await run_in_threadpool(
        client.order.fetch,
        razorpay_order_id,
    )

    if raw_order.get("id") != razorpay_order_id:

        raise OrderDataConflictError(
            "Razorpay returned an unexpected order ID."
        )

    async with database_transaction(session):

        order = await persist_razorpay_order(
            session,
            raw_order,
        )

        response = build_order_response(order)

    return response


async def get_order_payments_async(
    session: AsyncSession,
    razorpay_order_id: str,
) -> OrderPaymentsResponse:
    """Synchronizes an order and its returned payment attempts."""

    raw_order = await run_in_threadpool(
        client.order.fetch,
        razorpay_order_id,
    )

    if raw_order.get("id") != razorpay_order_id:

        raise OrderDataConflictError(
            "Razorpay returned an unexpected order ID."
        )

    raw_collection = await run_in_threadpool(
        client.order.payments,
        razorpay_order_id,
    )

    raw_payments = raw_collection.get("items")

    if not isinstance(raw_payments, list):

        raise RazorpayDataMappingError(
            "Invalid Razorpay payment collection."
        )

    if raw_collection.get("count") != len(raw_payments):

        raise RazorpayDataMappingError(
            "Razorpay payment collection count is inconsistent."
        )

    # Validate the relationship before writing any records.
    for raw_payment in raw_payments:

        if (
            not isinstance(raw_payment, dict)
            or raw_payment.get("order_id") != razorpay_order_id
        ):

            raise PaymentDataConflictError(
                "Payment does not belong to the requested order."
            )

    async with database_transaction(session):

        await persist_razorpay_order(
            session,
            raw_order,
        )

        responses = []

        for raw_payment in raw_payments:

            payment = await persist_razorpay_payment(
                session,
                raw_payment,
            )

            responses.append(
                build_payment_response(
                    payment,
                    razorpay_order_id,
                )
            )

        response = OrderPaymentsResponse(
            order_id=razorpay_order_id,
            count=len(responses),
            items=responses,
        )

    return response


async def get_payment_async(
    session: AsyncSession,
    razorpay_payment_id: str,
) -> PaymentResponse:
    """Fetches and synchronizes a payment and its order."""

    raw_payment = await run_in_threadpool(
        client.payment.fetch,
        razorpay_payment_id,
    )

    if raw_payment.get("id") != razorpay_payment_id:

        raise PaymentDataConflictError(
            "Razorpay returned an unexpected payment ID."
        )

    try:

        payment_data = RazorpayPaymentData.model_validate(
            raw_payment
        )

    except ValidationError:

        raise RazorpayDataMappingError(
            "Invalid Razorpay payment information."
        ) from None

    raw_order = None

    if payment_data.order_id is not None:

        raw_order = await run_in_threadpool(
            client.order.fetch,
            payment_data.order_id,
        )

    async with database_transaction(session):

        payment = await persist_razorpay_payment(
            session,
            raw_payment,
            raw_order,
        )

        stored_order_id = None

        if payment.order_id is not None:

            repository = OrderRepository(session)

            order = await repository.get_by_id(
                payment.order_id
            )

            if order is None:

                raise PaymentDataConflictError(
                    "Stored payment order could not be resolved."
                )

            stored_order_id = order.razorpay_order_id

        response = build_payment_response(
            payment,
            stored_order_id,
        )

    return response


async def verify_payment_async(
    session: AsyncSession,
    request: PaymentVerifyRequest,
    trusted_order_id: str,
) -> PaymentVerifyResponse:
    """Verifies a trusted payment and persists its information."""

    # Reuse the existing signature verification service.
    verification = await run_in_threadpool(
        verify_payment,
        request,
        trusted_order_id,
    )

    if not verification.verified:

        raise PaymentMismatchError(
            "Payment verification was unsuccessful."
        )

    raw_payment = await run_in_threadpool(
        client.payment.fetch,
        request.razorpay_payment_id,
    )

    raw_order = await run_in_threadpool(
        client.order.fetch,
        trusted_order_id,
    )

    # Revalidate the fetched payment before persistence.
    if (
        raw_payment.get("id")
        != request.razorpay_payment_id

        or raw_payment.get("order_id")
        != trusted_order_id

        or raw_order.get("id")
        != trusted_order_id

        or raw_payment.get("amount")
        != raw_order.get("amount")

        or raw_payment.get("currency")
        != raw_order.get("currency")

        or raw_payment.get("status") != "captured"

        or raw_payment.get("captured") is not True
    ):

        raise PaymentMismatchError(
            "Payment information changed during verification."
        )

    async with database_transaction(session):

        payment = await persist_razorpay_payment(
            session,
            raw_payment,
            raw_order,
        )

        if (
            payment.status != "captured"
            or not payment.captured
        ):

            raise PaymentMismatchError(
                "Stored payment is not in a captured state."
            )

        response = verification.model_copy(
            update={
                "payment_status": payment.status,
                "captured": payment.captured,
            }
        )

    return response