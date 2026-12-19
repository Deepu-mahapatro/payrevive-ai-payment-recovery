"""Build recovery action plans without external side effects."""

from datetime import datetime, timedelta, timezone
from types import MappingProxyType
from uuid import uuid4

from app.recovery.action_space import (
    RECOVERY_ACTIONS,
    IMMEDIATE_RETRY,
    DELAYED_RETRY,
    REQUEST_REAUTHENTICATION,
    REQUEST_CORRECTION,
    NOTIFY_CUSTOMER,
    ESCALATE_MERCHANT,
    MANUAL_REVIEW,
    STOP_RETRY,
)

from app.recovery.execution_config import (
    EXECUTION_CONFIG_VERSION,
    get_execution_action_config,
    validate_execution_configuration,
)

from app.schemas.recovery_execution import (
    RecoveryExecutionPlanRequest,
    RecoveryExecutionPlan,
    ExecutionPlanningStatus,
)


def _build_plan(
    request: RecoveryExecutionPlanRequest,
    *,
    expected_action: str,
    planning_status: ExecutionPlanningStatus,
    message: str,
) -> RecoveryExecutionPlan:

    validate_execution_configuration()

    if not isinstance(
        request,
        RecoveryExecutionPlanRequest,
    ):
        raise TypeError(
            "Invalid recovery execution request."
        )

    request = RecoveryExecutionPlanRequest.model_validate(
        request.model_dump()
    )

    if request.selected_action != expected_action:
        raise ValueError(
            "Recovery action handler mismatch."
        )

    configuration = get_execution_action_config(
        request.selected_action
    )

    created_at = datetime.now(timezone.utc)

    minimum_delay = max(
        configuration.minimum_delay_minutes,
        request.minimum_delay_minutes or 0,
    )

    earliest_execution_at = None

    if request.selected_action == DELAYED_RETRY:

        earliest_execution_at = (
            created_at
            + timedelta(minutes=minimum_delay)
        )

    return RecoveryExecutionPlan(
        plan_id=uuid4(),
        decision_id=request.decision_id,
        payment_id=request.payment_id,
        order_id=request.order_id,
        selected_action=request.selected_action,
        operation=configuration.operation,
        planning_status=planning_status,
        outstanding_amount_paise=(
            request.outstanding_amount_paise
        ),
        currency=request.currency,
        requires_retry_authorization=(
            configuration.requires_retry_authorization
        ),
        requires_customer_interaction=(
            configuration.requires_customer_interaction
        ),
        requires_gateway_operation=(
            configuration.requires_gateway_operation
        ),
        minimum_delay_minutes=minimum_delay,
        earliest_execution_at=earliest_execution_at,
        message=message,
        configuration_version=(
            EXECUTION_CONFIG_VERSION
        ),
        created_at=created_at,
    )


def handle_immediate_retry(
    request: RecoveryExecutionPlanRequest,
) -> RecoveryExecutionPlan:

    return _build_plan(
        request,
        expected_action=IMMEDIATE_RETRY,
        planning_status="SIMULATED",
        message=(
            "Customer-initiated payment recovery "
            "planned. No payment retry performed."
        ),
    )


def handle_delayed_retry(
    request: RecoveryExecutionPlanRequest,
) -> RecoveryExecutionPlan:

    return _build_plan(
        request,
        expected_action=DELAYED_RETRY,
        planning_status="SIMULATED",
        message=(
            "Delayed recovery timing calculated. "
            "No payment retry or task scheduled."
        ),
    )


def handle_reauthentication(
    request: RecoveryExecutionPlanRequest,
) -> RecoveryExecutionPlan:

    return _build_plan(
        request,
        expected_action=REQUEST_REAUTHENTICATION,
        planning_status="SIMULATED",
        message=(
            "Customer reauthentication planned. "
            "No authentication request sent."
        ),
    )


def handle_correction(
    request: RecoveryExecutionPlanRequest,
) -> RecoveryExecutionPlan:

    return _build_plan(
        request,
        expected_action=REQUEST_CORRECTION,
        planning_status="SIMULATED",
        message=(
            "Payment information correction planned. "
            "No customer information collected."
        ),
    )


def handle_customer_notification(
    request: RecoveryExecutionPlanRequest,
) -> RecoveryExecutionPlan:

    return _build_plan(
        request,
        expected_action=NOTIFY_CUSTOMER,
        planning_status="SIMULATED",
        message=(
            "Internal notification intent prepared. "
            "No customer notification sent."
        ),
    )


def handle_merchant_escalation(
    request: RecoveryExecutionPlanRequest,
) -> RecoveryExecutionPlan:

    return _build_plan(
        request,
        expected_action=ESCALATE_MERCHANT,
        planning_status="SIMULATED",
        message=(
            "Internal merchant escalation intent prepared. "
            "No external communication performed."
        ),
    )


def handle_manual_review(
    request: RecoveryExecutionPlanRequest,
) -> RecoveryExecutionPlan:

    return _build_plan(
        request,
        expected_action=MANUAL_REVIEW,
        planning_status="MANUAL_REVIEW_REQUIRED",
        message=(
            "Manual verification required. "
            "Payment recovery remains blocked."
        ),
    )


def handle_stop_retry(
    request: RecoveryExecutionPlanRequest,
) -> RecoveryExecutionPlan:

    return _build_plan(
        request,
        expected_action=STOP_RETRY,
        planning_status="STOPPED",
        message=(
            "Recovery termination plan prepared. "
            "No payment operation performed."
        ),
    )


ACTION_HANDLERS = MappingProxyType({

    IMMEDIATE_RETRY: handle_immediate_retry,

    DELAYED_RETRY: handle_delayed_retry,

    REQUEST_REAUTHENTICATION: handle_reauthentication,

    REQUEST_CORRECTION: handle_correction,

    NOTIFY_CUSTOMER: handle_customer_notification,

    ESCALATE_MERCHANT: handle_merchant_escalation,

    MANUAL_REVIEW: handle_manual_review,

    STOP_RETRY: handle_stop_retry,

})


class RecoveryActionHandlerRegistry:

    def __init__(self) -> None:

        if set(ACTION_HANDLERS) != set(
            RECOVERY_ACTIONS
        ):
            raise ValueError(
                "Incomplete recovery handler registry."
            )

    def build_plan(
        self,
        request: RecoveryExecutionPlanRequest,
    ) -> RecoveryExecutionPlan:

        if not isinstance(
            request,
            RecoveryExecutionPlanRequest,
        ):
            raise TypeError(
                "Invalid recovery execution request."
            )

        handler = ACTION_HANDLERS.get(
            request.selected_action
        )

        if handler is None:
            raise ValueError(
                "Unsupported recovery execution action."
            )

        return handler(request)


recovery_action_handlers = (
    RecoveryActionHandlerRegistry()
)