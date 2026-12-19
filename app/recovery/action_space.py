
"""Recovery action definitions and validation utilities."""

from types import MappingProxyType
from typing import Any

from app.core.constants import FAILURE_CAUSES

from app.core.exceptions import PaymentRecoveryError


class ActionSpaceError(PaymentRecoveryError):
    """Invalid recovery action or action configuration."""


RECOVERY_POLICY_VERSION = "1.0.0"


# Supported recovery actions
IMMEDIATE_RETRY = "IMMEDIATE_RETRY"

DELAYED_RETRY = "DELAYED_RETRY"

REQUEST_REAUTHENTICATION = "REQUEST_REAUTHENTICATION"

REQUEST_CORRECTION = "REQUEST_CORRECTION"

NOTIFY_CUSTOMER = "NOTIFY_CUSTOMER"

ESCALATE_MERCHANT = "ESCALATE_MERCHANT"

MANUAL_REVIEW = "MANUAL_REVIEW"

STOP_RETRY = "STOP_RETRY"


RECOVERY_ACTIONS = (
    IMMEDIATE_RETRY,
    DELAYED_RETRY,
    REQUEST_REAUTHENTICATION,
    REQUEST_CORRECTION,
    NOTIFY_CUSTOMER,
    ESCALATE_MERCHANT,
    MANUAL_REVIEW,
    STOP_RETRY,
)


# Actions supported by adaptive learning
LEARNABLE_ACTIONS = (
    IMMEDIATE_RETRY,
    DELAYED_RETRY,
    REQUEST_REAUTHENTICATION,
    REQUEST_CORRECTION,
    NOTIFY_CUSTOMER,
    ESCALATE_MERCHANT,
)


# Actions controlled by safety routing
NON_LEARNABLE_ACTIONS = (
    MANUAL_REVIEW,
    STOP_RETRY,
)


RETRY_ACTIONS = frozenset({
    IMMEDIATE_RETRY,
    DELAYED_RETRY,
})


CUSTOMER_INTERACTION_ACTIONS = frozenset({
    REQUEST_REAUTHENTICATION,
    REQUEST_CORRECTION,
    NOTIFY_CUSTOMER,
})


MAX_RETRY_ATTEMPTS = 3

DELAYED_RETRY_MINUTES = 15


# Recovery action configuration
RECOVERY_ACTION_CONFIG = MappingProxyType({

    IMMEDIATE_RETRY: MappingProxyType({
        "description": "Retry an eligible temporary failure",
        "requires_retry_authorization": True,
        "requires_customer_interaction": False,
        "minimum_delay_minutes": 0,
    }),

    DELAYED_RETRY: MappingProxyType({
        "description": "Retry after a configured delay",
        "requires_retry_authorization": True,
        "requires_customer_interaction": False,
        "minimum_delay_minutes": DELAYED_RETRY_MINUTES,
    }),

    REQUEST_REAUTHENTICATION: MappingProxyType({
        "description": "Request customer authentication",
        "requires_retry_authorization": False,
        "requires_customer_interaction": True,
        "minimum_delay_minutes": 0,
    }),

    REQUEST_CORRECTION: MappingProxyType({
        "description": "Request corrected payment information",
        "requires_retry_authorization": False,
        "requires_customer_interaction": True,
        "minimum_delay_minutes": 0,
    }),

    NOTIFY_CUSTOMER: MappingProxyType({
        "description": "Notify the customer about the failure",
        "requires_retry_authorization": False,
        "requires_customer_interaction": True,
        "minimum_delay_minutes": 0,
    }),

    ESCALATE_MERCHANT: MappingProxyType({
        "description": "Escalate a merchant-side issue",
        "requires_retry_authorization": False,
        "requires_customer_interaction": False,
        "minimum_delay_minutes": 0,
    }),

    MANUAL_REVIEW: MappingProxyType({
        "description": "Request human verification",
        "requires_retry_authorization": False,
        "requires_customer_interaction": False,
        "minimum_delay_minutes": 0,
    }),

    STOP_RETRY: MappingProxyType({
        "description": "Stop further recovery attempts",
        "requires_retry_authorization": False,
        "requires_customer_interaction": False,
        "minimum_delay_minutes": 0,
    }),

})


# Failure-specific candidate actions
FAILURE_CAUSE_ACTION_MAPPING = MappingProxyType({

    "AUTH_TIMEOUT": (
        REQUEST_REAUTHENTICATION,
        NOTIFY_CUSTOMER,
        MANUAL_REVIEW,
    ),

    "BANK_DOWNTIME": (
        DELAYED_RETRY,
        NOTIFY_CUSTOMER,
        MANUAL_REVIEW,
    ),

    "INSUFFICIENT_FUNDS": (
        NOTIFY_CUSTOMER,
        MANUAL_REVIEW,
    ),

    "MERCHANT_ERROR": (
        ESCALATE_MERCHANT,
        MANUAL_REVIEW,
    ),

    "NETWORK_TRANSIENT": (
        IMMEDIATE_RETRY,
        DELAYED_RETRY,
        NOTIFY_CUSTOMER,
        MANUAL_REVIEW,
    ),

    "PERMANENT_DECLINE": (
        STOP_RETRY,
    ),

    "WRONG_CREDENTIALS": (
        REQUEST_CORRECTION,
        NOTIFY_CUSTOMER,
        MANUAL_REVIEW,
    ),

})


def validate_recovery_action(action: str) -> str:
    """Validate a supported recovery action."""

    if not isinstance(action, str):

        raise ActionSpaceError(
            "Recovery action must be a string"
        )

    if action not in RECOVERY_ACTIONS:

        raise ActionSpaceError(
            f"Unsupported recovery action: {action}"
        )

    return action


def validate_failure_cause(failure_cause: str) -> str:
    """Validate a supported payment failure cause."""

    if not isinstance(failure_cause, str):

        raise ActionSpaceError(
            "Failure cause must be a string"
        )

    if failure_cause not in FAILURE_CAUSE_ACTION_MAPPING:

        raise ActionSpaceError(
            f"Unsupported failure cause: {failure_cause}"
        )

    return failure_cause


def get_action_configuration(
    action: str,
) -> dict[str, Any]:
    """Return an independent action configuration."""

    action = validate_recovery_action(action)

    return dict(RECOVERY_ACTION_CONFIG[action])


def get_candidate_actions(
    failure_cause: str,
) -> tuple[str, ...]:
    """Return candidate actions for a failure cause."""

    failure_cause = validate_failure_cause(
        failure_cause
    )

    return FAILURE_CAUSE_ACTION_MAPPING[
        failure_cause
    ]


def get_learnable_candidate_actions(
    failure_cause: str,
) -> tuple[str, ...]:
    """Return learnable candidates before safety filtering."""

    candidates = get_candidate_actions(
        failure_cause
    )

    return tuple(
        action
        for action in candidates
        if action in LEARNABLE_ACTIONS
    )


def is_learnable_action(action: str) -> bool:
    """Check whether an action supports learning."""

    action = validate_recovery_action(action)

    return action in LEARNABLE_ACTIONS


def is_retry_action(action: str) -> bool:
    """Check whether an action recommends a retry."""

    action = validate_recovery_action(action)

    return action in RETRY_ACTIONS


def requires_retry_authorization(
    action: str,
) -> bool:
    """Check whether retry authorization is required."""

    configuration = get_action_configuration(
        action
    )

    return configuration[
        "requires_retry_authorization"
    ]


def requires_customer_interaction(
    action: str,
) -> bool:
    """Check whether customer interaction is required."""

    configuration = get_action_configuration(
        action
    )

    return configuration[
        "requires_customer_interaction"
    ]


def get_minimum_delay_minutes(
    action: str,
) -> int:
    """Return the configured minimum action delay."""

    configuration = get_action_configuration(
        action
    )

    return configuration[
        "minimum_delay_minutes"
    ]


def validate_action_space() -> None:
    """Validate action definitions and configuration."""

    actions = set(RECOVERY_ACTIONS)

    learnable = set(LEARNABLE_ACTIONS)

    non_learnable = set(NON_LEARNABLE_ACTIONS)

    if len(RECOVERY_ACTIONS) != 8 or len(actions) != 8:

        raise ActionSpaceError(
            "Invalid recovery action count"
        )

    if (
        len(LEARNABLE_ACTIONS) != 6
        or len(learnable) != 6
    ):

        raise ActionSpaceError(
            "Invalid learnable action count"
        )

    if (
        len(NON_LEARNABLE_ACTIONS) != 2
        or len(non_learnable) != 2
    ):

        raise ActionSpaceError(
            "Invalid non-learnable action count"
        )

    if learnable & non_learnable:

        raise ActionSpaceError(
            "Overlapping action categories"
        )

    if learnable | non_learnable != actions:

        raise ActionSpaceError(
            "Incomplete action classification"
        )

    if set(RECOVERY_ACTION_CONFIG) != actions:

        raise ActionSpaceError(
            "Incomplete action configuration"
        )

    if set(FAILURE_CAUSE_ACTION_MAPPING) != set(
        FAILURE_CAUSES
    ):

        raise ActionSpaceError(
            "Failure cause mapping mismatch"
        )

    if RETRY_ACTIONS != {
        IMMEDIATE_RETRY,
        DELAYED_RETRY,
    }:

        raise ActionSpaceError(
            "Invalid retry action classification"
        )

    if CUSTOMER_INTERACTION_ACTIONS != {
        REQUEST_REAUTHENTICATION,
        REQUEST_CORRECTION,
        NOTIFY_CUSTOMER,
    }:

        raise ActionSpaceError(
            "Invalid customer interaction classification"
        )

    if not RETRY_ACTIONS <= learnable:

        raise ActionSpaceError(
            "Retry actions must be learnable"
        )

    if not CUSTOMER_INTERACTION_ACTIONS <= learnable:

        raise ActionSpaceError(
            "Customer interaction actions must be learnable"
        )

    if (
        type(MAX_RETRY_ATTEMPTS) is not int
        or MAX_RETRY_ATTEMPTS != 3
    ):

        raise ActionSpaceError(
            "Invalid maximum retry attempts"
        )

    if (
        type(DELAYED_RETRY_MINUTES) is not int
        or DELAYED_RETRY_MINUTES != 15
    ):

        raise ActionSpaceError(
            "Invalid delayed retry interval"
        )

    required_fields = {
        "description",
        "requires_retry_authorization",
        "requires_customer_interaction",
        "minimum_delay_minutes",
    }

    for action, configuration in (
        RECOVERY_ACTION_CONFIG.items()
    ):

        if set(configuration) != required_fields:

            raise ActionSpaceError(
                f"Invalid configuration fields: {action}"
            )

        description = configuration["description"]

        if (
            not isinstance(description, str)
            or not description.strip()
        ):

            raise ActionSpaceError(
                f"Invalid action description: {action}"
            )

        retry_required = configuration[
            "requires_retry_authorization"
        ]

        customer_required = configuration[
            "requires_customer_interaction"
        ]

        if type(retry_required) is not bool:

            raise ActionSpaceError(
                f"Invalid retry authorization flag: {action}"
            )

        if type(customer_required) is not bool:

            raise ActionSpaceError(
                f"Invalid customer interaction flag: {action}"
            )

        if retry_required != (action in RETRY_ACTIONS):

            raise ActionSpaceError(
                f"Retry authorization mismatch: {action}"
            )

        if customer_required != (
            action in CUSTOMER_INTERACTION_ACTIONS
        ):

            raise ActionSpaceError(
                f"Customer interaction mismatch: {action}"
            )

        delay = configuration["minimum_delay_minutes"]

        expected_delay = (
            DELAYED_RETRY_MINUTES
            if action == DELAYED_RETRY
            else 0
        )

        if (
            type(delay) is not int
            or delay != expected_delay
        ):

            raise ActionSpaceError(
                f"Invalid minimum action delay: {action}"
            )

    for cause, candidates in (
        FAILURE_CAUSE_ACTION_MAPPING.items()
    ):

        if not candidates:

            raise ActionSpaceError(
                f"Empty action mapping: {cause}"
            )

        if len(candidates) != len(set(candidates)):

            raise ActionSpaceError(
                f"Duplicate candidate actions: {cause}"
            )

        if not set(candidates) <= actions:

            raise ActionSpaceError(
                f"Unsupported candidate action: {cause}"
            )

        if cause == "PERMANENT_DECLINE":

            if candidates != (STOP_RETRY,):

                raise ActionSpaceError(
                    "Permanent decline must stop retries"
                )

        else:

            if MANUAL_REVIEW not in candidates:

                raise ActionSpaceError(
                    f"Missing manual review fallback: {cause}"
                )

            if STOP_RETRY in candidates:

                raise ActionSpaceError(
                    f"Unexpected stop retry mapping: {cause}"
                )


# Validate definitions when the module is imported
validate_action_space()
