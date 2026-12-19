"""Define protected recovery execution configuration."""

from dataclasses import dataclass
from types import MappingProxyType

from app.recovery.action_space import (
    RECOVERY_ACTIONS,
    MAX_RETRY_ATTEMPTS,
    DELAYED_RETRY_MINUTES,
    IMMEDIATE_RETRY,
    DELAYED_RETRY,
    REQUEST_REAUTHENTICATION,
    REQUEST_CORRECTION,
    NOTIFY_CUSTOMER,
    ESCALATE_MERCHANT,
    MANUAL_REVIEW,
    STOP_RETRY,
    get_action_configuration,
    validate_recovery_action,
)


EXECUTION_CONFIG_VERSION = "1.0.0"

EXECUTION_MODE = "SIMULATION_ONLY"

LIVE_EXECUTION_ENABLED = False

GATEWAY_OPERATIONS_ENABLED = False

AUTOMATIC_PAYMENT_RETRY_ENABLED = False

CUSTOMER_COMMUNICATION_ENABLED = False

EXECUTION_LEARNING_ENABLED = False

EXECUTION_FEEDBACK_ENABLED = False

EXECUTION_MAX_RETRY_ATTEMPTS = MAX_RETRY_ATTEMPTS

EXECUTION_MINIMUM_DELAY_MINUTES = DELAYED_RETRY_MINUTES


@dataclass(frozen=True, slots=True)
class ExecutionActionConfig:

    action: str

    operation: str

    requires_retry_authorization: bool

    requires_customer_interaction: bool

    requires_gateway_operation: bool

    minimum_delay_minutes: int


def _build_configuration(
    action: str,
    operation: str,
    requires_gateway_operation: bool = False,
) -> ExecutionActionConfig:

    configuration = get_action_configuration(action)

    return ExecutionActionConfig(
        action=action,
        operation=operation,
        requires_retry_authorization=configuration[
            "requires_retry_authorization"
        ],
        requires_customer_interaction=configuration[
            "requires_customer_interaction"
        ],
        requires_gateway_operation=(
            requires_gateway_operation
        ),
        minimum_delay_minutes=configuration[
            "minimum_delay_minutes"
        ],
    )


EXECUTION_ACTION_CONFIG = MappingProxyType({

    IMMEDIATE_RETRY: _build_configuration(
        IMMEDIATE_RETRY,
        "CUSTOMER_PAYMENT_RECOVERY",
        True,
    ),

    DELAYED_RETRY: _build_configuration(
        DELAYED_RETRY,
        "DELAYED_PAYMENT_RECOVERY",
        True,
    ),

    REQUEST_REAUTHENTICATION: _build_configuration(
        REQUEST_REAUTHENTICATION,
        "CUSTOMER_REAUTHENTICATION",
        True,
    ),

    REQUEST_CORRECTION: _build_configuration(
        REQUEST_CORRECTION,
        "CUSTOMER_PAYMENT_CORRECTION",
        True,
    ),

    NOTIFY_CUSTOMER: _build_configuration(
        NOTIFY_CUSTOMER,
        "CUSTOMER_NOTIFICATION_INTENT",
    ),

    ESCALATE_MERCHANT: _build_configuration(
        ESCALATE_MERCHANT,
        "MERCHANT_ESCALATION_INTENT",
    ),

    MANUAL_REVIEW: _build_configuration(
        MANUAL_REVIEW,
        "MANUAL_REVIEW_INTENT",
    ),

    STOP_RETRY: _build_configuration(
        STOP_RETRY,
        "TERMINATE_RECOVERY",
    ),

})


def get_execution_action_config(
    action: str,
) -> ExecutionActionConfig:

    validate_recovery_action(action)

    return EXECUTION_ACTION_CONFIG[action]


def validate_execution_configuration() -> None:

    if set(EXECUTION_ACTION_CONFIG) != set(
        RECOVERY_ACTIONS
    ):
        raise ValueError(
            "Incomplete execution action configuration."
        )

    if EXECUTION_MODE != "SIMULATION_ONLY":
        raise ValueError(
            "Unsupported execution mode."
        )

    protected_settings = (
        LIVE_EXECUTION_ENABLED,
        GATEWAY_OPERATIONS_ENABLED,
        AUTOMATIC_PAYMENT_RETRY_ENABLED,
        CUSTOMER_COMMUNICATION_ENABLED,
        EXECUTION_LEARNING_ENABLED,
        EXECUTION_FEEDBACK_ENABLED,
    )

    if any(value is not False for value in protected_settings):
        raise ValueError(
            "Protected execution settings are invalid."
        )

    if EXECUTION_MAX_RETRY_ATTEMPTS != MAX_RETRY_ATTEMPTS:
        raise ValueError(
            "Execution retry limit mismatch."
        )

    if (
        EXECUTION_MINIMUM_DELAY_MINUTES
        != DELAYED_RETRY_MINUTES
    ):
        raise ValueError(
            "Execution delay configuration mismatch."
        )

    for action, configuration in (
        EXECUTION_ACTION_CONFIG.items()
    ):

        original = get_action_configuration(action)

        if configuration.action != action:
            raise ValueError(
                "Execution action identity mismatch."
            )

        if (
            configuration.requires_retry_authorization
            != original["requires_retry_authorization"]
        ):
            raise ValueError(
                "Retry authorization configuration mismatch."
            )

        if (
            configuration.requires_customer_interaction
            != original["requires_customer_interaction"]
        ):
            raise ValueError(
                "Customer interaction configuration mismatch."
            )

        if (
            configuration.minimum_delay_minutes
            != original["minimum_delay_minutes"]
        ):
            raise ValueError(
                "Minimum delay configuration mismatch."
            )


validate_execution_configuration()