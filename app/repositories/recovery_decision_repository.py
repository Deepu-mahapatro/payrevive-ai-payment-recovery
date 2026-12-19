"""Manage persisted payment recovery decisions."""

import json
import math
import re

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ResourceNotFoundError

from app.db.models import (
    Order,
    Payment,
    Prediction,
    RecoveryDecision,
)


DECISION_STATUSES = {
    "RECOVERY_RECOMMENDED",
    "MANUAL_REVIEW_REQUIRED",
    "STOP_RETRY",
    "DECISION_FAILED",
}

RECOVERY_ACTIONS = {
    "IMMEDIATE_RETRY",
    "DELAYED_RETRY",
    "REQUEST_REAUTHENTICATION",
    "REQUEST_CORRECTION",
    "NOTIFY_CUSTOMER",
    "ESCALATE_MERCHANT",
    "MANUAL_REVIEW",
    "STOP_RETRY",
}

SAFETY_FLAGS = {
    "simulation_only": True,
    "recovery_blocked": True,
    "execution_authorized": False,
    "automatic_payment_retry_allowed": False,
    "manual_review_required": True,
    "learning_allowed": False,
    "feedback_expected": False,
    "deployment_status": "NOT_APPROVED",
}

MODEL_COLUMNS = set(
    RecoveryDecision.__table__.columns.keys()
)

RESPONSE_FIELDS = (
    MODEL_COLUMNS
    - {"id", "updated_at"}
    | {"decision_id", "order_id"}
)


def validate_payment_id(payment_id: str) -> None:

    if (
        not isinstance(payment_id, str)
        or not re.fullmatch(
            r"pay_[A-Za-z0-9_-]{1,96}",
            payment_id,
        )
    ):

        raise ValueError(
            "Invalid payment identifier."
        )


def validate_probability(
    value: Any,
    field: str,
) -> None:

    if value is None:
        return

    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or not 0 <= value <= 1
    ):

        raise ValueError(
            f"Invalid probability: {field}"
        )


def validate_uuid(value: Any) -> UUID:

    try:

        return UUID(str(value))

    except (ValueError, TypeError, AttributeError):

        raise ValueError(
            "Invalid UUID identifier."
        ) from None


def validate_timestamp(value: Any) -> datetime:

    if isinstance(value, str):

        value = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):

        raise ValueError(
            "Timezone-aware timestamp required."
        )

    return value


def validate_decision_payload(
    payload: dict[str, Any],
) -> None:

    if not isinstance(payload, dict):

        raise ValueError(
            "Decision payload must be a dictionary."
        )

    if set(payload) != RESPONSE_FIELDS:

        missing = RESPONSE_FIELDS - set(payload)

        unexpected = set(payload) - RESPONSE_FIELDS

        raise ValueError(
            f"Invalid decision fields. "
            f"Missing: {sorted(missing)}; "
            f"Unexpected: {sorted(unexpected)}"
        )

    json.dumps(
        payload,
        allow_nan=False,
    )

    validate_payment_id(
        payload["payment_id"]
    )

    validate_uuid(
        payload["decision_id"]
    )

    validate_timestamp(
        payload["created_at"]
    )

    if payload["prediction_id"] is not None:

        validate_uuid(
            payload["prediction_id"]
        )

    if payload["decision_source"] != "DATABASE":

        raise ValueError(
            "Controlled simulation cannot be persisted."
        )

    for field, expected in SAFETY_FLAGS.items():

        value = payload.get(field)

        if isinstance(expected, bool):

            valid = value is expected

        else:

            valid = value == expected

        if not valid:

            raise ValueError(
                f"Unsafe decision field: {field}"
            )

    status = payload["decision_status"]

    if status not in DECISION_STATUSES:

        raise ValueError(
            "Invalid decision status."
        )

    action = payload["selected_action"]

    if action not in RECOVERY_ACTIONS:

        raise ValueError(
            "Invalid recovery action."
        )

    eligible = payload["eligible_actions"]

    if (
        not isinstance(eligible, list)
        or not eligible
        or not all(
            isinstance(item, str)
            and item in RECOVERY_ACTIONS
            for item in eligible
        )
        or len(set(eligible)) != len(eligible)
        or action not in eligible
    ):

        raise ValueError(
            "Invalid eligible recovery actions."
        )

    excluded = payload["excluded_actions"]

    if (
        not isinstance(excluded, dict)
        or not all(
            key in RECOVERY_ACTIONS
            and isinstance(reasons, list)
            and all(
                isinstance(reason, str)
                for reason in reasons
            )
            for key, reasons in excluded.items()
        )
    ):

        raise ValueError(
            "Invalid excluded recovery actions."
        )

    amount = payload["payment_amount_paise"]

    if type(amount) is not int or amount <= 0:

        raise ValueError(
            "Invalid payment amount."
        )

    outstanding = payload[
        "outstanding_amount_paise"
    ]

    if outstanding is not None and (
        type(outstanding) is not int
        or outstanding < 0
    ):

        raise ValueError(
            "Invalid outstanding amount."
        )

    if not isinstance(
        payload["currency"], str
    ) or not re.fullmatch(
        r"[A-Z]{3}",
        payload["currency"],
    ):

        raise ValueError(
            "Invalid currency."
        )

    for field in (
        "diagnosis_confidence",
        "sampled_probability",
        "posterior_mean",
    ):

        validate_probability(
            payload[field],
            field,
        )

    latency = payload["latency_ms"]

    if (
        type(latency) not in (int, float)
        or not math.isfinite(latency)
        or latency < 0
    ):

        raise ValueError(
            "Invalid decision latency."
        )

    delay = payload["minimum_delay_minutes"]

    if delay is not None and (
        type(delay) is not int
        or delay < 0
    ):

        raise ValueError(
            "Invalid recovery delay."
        )

    explanation = payload["explanation"]

    if not isinstance(explanation, dict):

        raise ValueError(
            "Invalid decision explanation."
        )

    for field in (
        "summary",
        "selection_reason",
    ):

        if (
            not isinstance(
                explanation.get(field),
                str,
            )
            or not explanation[field].strip()
        ):

            raise ValueError(
                f"Missing explanation field: {field}"
            )

    reasons = explanation.get(
        "block_reasons"
    )

    if (
        not isinstance(reasons, list)
        or not all(
            isinstance(reason, str)
            for reason in reasons
        )
    ):

        raise ValueError(
            "Invalid decision block reasons."
        )

    # Persist safety-routing decisions only.

    if status == "RECOVERY_RECOMMENDED":

        raise ValueError(
            "Live policy recommendations are "
            "not approved for persistence."
        )

    if payload["selection_method"] != "SAFETY_ROUTING":

        raise ValueError(
            "Unsupported live selection method."
        )

    if status == "STOP_RETRY":

        expected_action = "STOP_RETRY"

        expected_eligibility = "TERMINAL"

    else:

        expected_action = "MANUAL_REVIEW"

        expected_eligibility = "BLOCKED"

    if (
        action != expected_action
        or eligible != [expected_action]
        or payload["eligibility_status"]
        != expected_eligibility
    ):

        raise ValueError(
            "Inconsistent safety-routing decision."
        )

    for field in (
        "context",
        "context_key",
        "sampled_probability",
        "posterior_mean",
    ):

        if payload[field] is not None:

            raise ValueError(
                f"Unexpected safety-routing field: {field}"
            )

    if payload["action_scores"] != []:

        raise ValueError(
            "Safety-routing decisions cannot "
            "contain policy scores."
        )


def serialize_recovery_decision(
    decision: RecoveryDecision,
    *,
    payment_id: str,
    order_id: str | None,
) -> dict[str, Any]:

    payload = {}

    for column in RecoveryDecision.__table__.columns:

        name = column.name

        value = getattr(decision, name)

        if isinstance(value, UUID):

            value = str(value)

        elif isinstance(value, datetime):

            value = value.isoformat()

        payload[name] = value

    payload["decision_id"] = payload.pop("id")

    payload["internal_payment_id"] = payload[
        "payment_id"
    ]

    payload["payment_id"] = payment_id

    payload["order_id"] = order_id

    json.dumps(
        payload,
        allow_nan=False,
    )

    return payload


class RecoveryDecisionRepository:

    def __init__(
        self,
        session: AsyncSession,
    ):

        self.session = session

    async def get_by_id(
        self,
        decision_id: UUID,
    ) -> RecoveryDecision | None:

        return await self.session.scalar(
            select(RecoveryDecision).where(
                RecoveryDecision.id == decision_id
            )
        )

    async def get_by_payment_id(
        self,
        payment_id: UUID,
    ) -> RecoveryDecision | None:

        return await self.session.scalar(
            select(RecoveryDecision).where(
                RecoveryDecision.payment_id
                == payment_id
            )
        )

    async def get_by_razorpay_id(
        self,
        payment_id: str,
    ) -> RecoveryDecision | None:

        validate_payment_id(payment_id)

        return await self.session.scalar(
            select(RecoveryDecision)
            .join(
                Payment,
                Payment.id
                == RecoveryDecision.payment_id,
            )
            .where(
                Payment.razorpay_payment_id
                == payment_id
            )
        )

    async def get_payload(
        self,
        *,
        payment_id: str,
    ) -> dict[str, Any] | None:

        validate_payment_id(payment_id)

        statement = (
            select(
                RecoveryDecision,
                Payment.razorpay_payment_id,
                Order.razorpay_order_id,
            )
            .join(
                Payment,
                Payment.id
                == RecoveryDecision.payment_id,
            )
            .outerjoin(
                Order,
                Order.id == Payment.order_id,
            )
            .where(
                Payment.razorpay_payment_id
                == payment_id
            )
            .execution_options(
                populate_existing=True
            )
        )

        result = await self.session.execute(
            statement
        )

        row = result.one_or_none()

        if row is None:

            return None

        decision, razorpay_id, order_id = row

        return serialize_recovery_decision(
            decision,
            payment_id=razorpay_id,
            order_id=order_id,
        )

    async def save(
        self,
        *,
        payment_id: str,
        payload: dict[str, Any],
    ) -> RecoveryDecision:

        validate_payment_id(payment_id)

        validate_decision_payload(payload)

        if payload["payment_id"] != payment_id:

            raise ValueError(
                "Decision payment identifier mismatch."
            )

        payment = await self.session.scalar(
            select(Payment)
            .where(
                Payment.razorpay_payment_id
                == payment_id
            )
            .with_for_update()
            .execution_options(
                populate_existing=True
            )
        )

        if payment is None:

            raise ResourceNotFoundError(
                "Payment record not found."
            )

        order = None

        if payment.order_id is not None:

            order = await self.session.scalar(
                select(Order)
                .where(
                    Order.id == payment.order_id
                )
                .with_for_update()
                .execution_options(
                    populate_existing=True
                )
            )

        prediction = await self.session.scalar(
            select(Prediction)
            .where(
                Prediction.payment_id == payment.id
            )
            .with_for_update()
            .execution_options(
                populate_existing=True
            )
        )

        expected_prediction_id = (
            str(prediction.id)
            if prediction is not None
            else None
        )

        if (
            payload["prediction_id"]
            != expected_prediction_id
        ):

            raise ValueError(
                "Prediction does not match payment."
            )

        expected_order_id = (
            order.razorpay_order_id
            if order is not None
            else None
        )

        if payload["order_id"] != expected_order_id:

            raise ValueError(
                "Order does not match payment."
            )

        if (
            payload["payment_amount_paise"]
            != payment.amount
            or payload["currency"]
            != payment.currency
        ):

            raise ValueError(
                "Payment amount or currency mismatch."
            )

        expected_outstanding = (
            order.amount_due
            if order is not None
            else None
        )

        if (
            payload["outstanding_amount_paise"]
            != expected_outstanding
        ):

            raise ValueError(
                "Outstanding amount has changed."
            )

        expected_diagnosis_status = (
            prediction.diagnosis_status
            if prediction is not None
            else None
        )

        if (
            payload["diagnosis_status"]
            != expected_diagnosis_status
        ):

            raise ValueError(
                "Diagnosis status mismatch."
            )

        for field, attribute in (
            ("predicted_cause", "predicted_cause"),
            ("diagnosis_confidence", "confidence"),
            ("model_version", "model_version"),
        ):

            expected = (
                getattr(prediction, attribute)
                if prediction is not None
                else None
            )

            if payload[field] != expected:

                raise ValueError(
                    f"Prediction field mismatch: {field}"
                )

        terminal = (
            str(payment.status).lower()
            in {
                "captured",
                "refunded",
                "cancelled",
                "recovered",
            }
            or payment.captured is True
            or (
                order is not None
                and (
                    str(order.status).lower() == "paid"
                    or order.amount_due == 0
                )
            )
        )

        if terminal and (
            payload["selected_action"] != "STOP_RETRY"
        ):

            raise ValueError(
                "Terminal payment must stop recovery."
            )

        if not terminal and (
            payload["selected_action"] == "STOP_RETRY"
        ):

            raise ValueError(
                "Terminal payment state not verified."
            )

        existing = await self.get_by_payment_id(
            payment.id
        )

        if existing is not None:

            return existing

        values = {
            key: value
            for key, value in payload.items()
            if key not in {
                "decision_id",
                "payment_id",
                "prediction_id",
                "order_id",
                "created_at",
            }
        }

        values.update(
            {
                "id": validate_uuid(
                    payload["decision_id"]
                ),
                "payment_id": payment.id,
                "prediction_id": (
                    prediction.id
                    if prediction is not None
                    else None
                ),
                "created_at": validate_timestamp(
                payload["created_at"]
                ), 
                "updated_at": validate_timestamp(
                payload["created_at"]
                ),
            }
        )

        statement = (
            insert(RecoveryDecision)
            .values(**values)
            .on_conflict_do_nothing(
                index_elements=["payment_id"]
            )
            .returning(RecoveryDecision)
        )

        result = await self.session.execute(
            statement
        )

        decision = result.scalar_one_or_none()

        if decision is not None:

            return decision

        existing = await self.get_by_payment_id(
            payment.id
        )

        if existing is None:

            raise RuntimeError(
                "Recovery decision persistence failed."
            )

        return existing

    @staticmethod
    def validate_filters(
        decision_status: str | None,
        selected_action: str | None,
    ) -> None:

        if (
            decision_status is not None
            and decision_status
            not in DECISION_STATUSES
        ):

            raise ValueError(
                "Invalid decision status filter."
            )

        if (
            selected_action is not None
            and selected_action
            not in RECOVERY_ACTIONS
        ):

            raise ValueError(
                "Invalid recovery action filter."
            )

    async def list_decisions(
        self,
        *,
        offset: int = 0,
        limit: int = 20,
        decision_status: str | None = None,
        selected_action: str | None = None,
    ) -> list[dict[str, Any]]:

        if type(offset) is not int or offset < 0:

            raise ValueError(
                "Invalid pagination offset."
            )

        if type(limit) is not int or not 1 <= limit <= 100:

            raise ValueError(
                "Invalid pagination limit."
            )

        self.validate_filters(
            decision_status,
            selected_action,
        )

        statement = (
            select(
                RecoveryDecision,
                Payment.razorpay_payment_id,
                Order.razorpay_order_id,
            )
            .join(
                Payment,
                Payment.id
                == RecoveryDecision.payment_id,
            )
            .outerjoin(
                Order,
                Order.id == Payment.order_id,
            )
        )

        if decision_status is not None:

            statement = statement.where(
                RecoveryDecision.decision_status
                == decision_status
            )

        if selected_action is not None:

            statement = statement.where(
                RecoveryDecision.selected_action
                == selected_action
            )

        statement = (
            statement
            .order_by(
                RecoveryDecision.created_at.desc(),
                RecoveryDecision.id.desc(),
            )
            .offset(offset)
            .limit(limit)
        )

        result = await self.session.execute(
            statement
        )

        return [
            serialize_recovery_decision(
                decision,
                payment_id=payment_id,
                order_id=order_id,
            )
            for decision, payment_id, order_id
            in result.all()
        ]

    async def count_decisions(
        self,
        *,
        decision_status: str | None = None,
        selected_action: str | None = None,
    ) -> int:

        self.validate_filters(
            decision_status,
            selected_action,
        )

        statement = select(
            func.count()
        ).select_from(
            RecoveryDecision
        )

        if decision_status is not None:

            statement = statement.where(
                RecoveryDecision.decision_status
                == decision_status
            )

        if selected_action is not None:

            statement = statement.where(
                RecoveryDecision.selected_action
                == selected_action
            )

        return int(
            await self.session.scalar(statement)
            or 0
        )