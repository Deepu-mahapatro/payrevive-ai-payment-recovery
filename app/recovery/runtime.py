"""Manage recovery runtime initialization and shutdown."""

import logging
import platform

from typing import Any

from app.recovery.policy_loader import (
    require_linux_runtime,
)

from app.recovery.policy_registry import (
    get_recovery_policy_registry,
)


logger = logging.getLogger(__name__)


def initialize_recovery_runtime() -> dict[str, Any]:

    require_linux_runtime()

    registry = get_recovery_policy_registry()

    registry.load()

    status = registry.get_status()

    logger.info(
        "Recovery runtime ready: policy_version=%s "
        "load_count=%s",
        status["policy_version"],
        status["load_count"],
    )

    return status


def get_recovery_runtime_status() -> dict[str, Any]:

    registry = get_recovery_policy_registry()

    return {
        "platform": platform.system(),
        "runtime_supported": (
            platform.system() == "Linux"
        ),
        **registry.get_status(),
    }


def create_recovery_state() -> dict[str, Any]:

    require_linux_runtime()

    initialize_recovery_runtime()

    registry = get_recovery_policy_registry()

    return registry.create_state()


def shutdown_recovery_runtime() -> None:

    registry = get_recovery_policy_registry()

    registry.clear()

    logger.info(
        "Recovery runtime shutdown completed"
    )