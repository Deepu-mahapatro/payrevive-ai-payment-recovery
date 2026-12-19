"""Prepare and simulate protected payment link operations."""

from hashlib import sha256
from threading import RLock
from typing import Protocol

from app.schemas.recovery_payment_link import (
    PaymentLinkSimulationRequest,
    PaymentLinkNotes,
    RazorpayPaymentLinkPayload,
    SimulatedPaymentLinkResponse,
)


class PaymentLinkConflictError(ValueError):

    pass


class PaymentLinkGatewayDisabledError(RuntimeError):

    pass


class PaymentLinkGateway(Protocol):

    def create(
        self,
        payload: RazorpayPaymentLinkPayload,
    ) -> SimulatedPaymentLinkResponse:

        ...


def build_recovery_reference(
    request: PaymentLinkSimulationRequest,
) -> str:

    identity = (
        f"{request.decision_id}:"
        f"{request.payment_id}:"
        f"{request.order_id}"
    )

    digest = sha256(
        identity.encode("utf-8")
    ).hexdigest()

    return f"rec_{digest[:32]}"


def build_payment_link_payload(
    request: PaymentLinkSimulationRequest,
) -> RazorpayPaymentLinkPayload:

    if not isinstance(
        request,
        PaymentLinkSimulationRequest,
    ):

        raise TypeError(
            "Invalid payment link simulation request."
        )

    request = (
        PaymentLinkSimulationRequest.model_validate(
            request.model_dump()
        )
    )

    return RazorpayPaymentLinkPayload(

        amount=request.amount_paise,

        currency=request.currency,

        reference_id=build_recovery_reference(
            request
        ),

        notes=PaymentLinkNotes(

            recovery_decision_id=str(
                request.decision_id
            ),

            original_payment_id=request.payment_id,

            original_order_id=request.order_id,
        ),
    )


def validate_simulated_response(
    payload: RazorpayPaymentLinkPayload,
    response: SimulatedPaymentLinkResponse,
) -> SimulatedPaymentLinkResponse:

    response = (
        SimulatedPaymentLinkResponse.model_validate(
            response.model_dump()
        )
    )

    if response.reference_id != payload.reference_id:

        raise ValueError(
            "Gateway reference mismatch."
        )

    if response.amount != payload.amount:

        raise ValueError(
            "Gateway amount mismatch."
        )

    if response.currency != payload.currency:

        raise ValueError(
            "Gateway currency mismatch."
        )

    expected_id = (
        "plink_sim_"
        + payload.reference_id.removeprefix("rec_")
    )

    if response.id != expected_id:

        raise ValueError(
            "Simulated link identity mismatch."
        )

    return response


class SimulatedPaymentLinkGateway:

    def __init__(self):

        self._lock = RLock()

        self._records = {}

        self._creation_count = 0

    @property
    def creation_count(self) -> int:

        with self._lock:

            return self._creation_count

    def create(
        self,
        payload: RazorpayPaymentLinkPayload,
    ) -> SimulatedPaymentLinkResponse:

        if not isinstance(
            payload,
            RazorpayPaymentLinkPayload,
        ):

            raise TypeError(
                "Invalid payment link payload."
            )

        payload = (
            RazorpayPaymentLinkPayload.model_validate(
                payload.model_dump()
            )
        )

        fingerprint = sha256(

            payload.model_dump_json().encode("utf-8")

        ).hexdigest()

        with self._lock:

            existing = self._records.get(
                payload.reference_id
            )

            if existing is not None:

                previous_fingerprint, response = existing

                if previous_fingerprint != fingerprint:

                    raise PaymentLinkConflictError(
                        "Recovery reference already exists "
                        "with different request data."
                    )

                return response

            response = SimulatedPaymentLinkResponse(

                id=(
                    "plink_sim_"
                    + payload.reference_id.removeprefix(
                        "rec_"
                    )
                ),

                reference_id=payload.reference_id,

                amount=payload.amount,

                currency=payload.currency,

                status="created",
            )

            response = validate_simulated_response(
                payload,
                response,
            )

            self._records[payload.reference_id] = (
                fingerprint,
                response,
            )

            self._creation_count += 1

            return response


class DisabledRazorpayPaymentLinkGateway:

    def create(
        self,
        payload: RazorpayPaymentLinkPayload,
    ) -> SimulatedPaymentLinkResponse:

        raise PaymentLinkGatewayDisabledError(
            "External Razorpay payment link creation "
            "is not authorized."
        )