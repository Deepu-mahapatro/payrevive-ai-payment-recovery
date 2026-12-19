"""Manage ML runtime initialization and cleanup."""

import logging
import platform

from app.ml.model_registry import get_model_registry

logger = logging.getLogger(__name__)


def initialize_ml_runtime() -> dict:
    """Initialize the ML registry in a supported environment."""

    import sys
    if sys.version_info[:2] != (3,13):
        raise RuntimeError("Saved calibration requires Python 3.13. Activate the WSL Python 3.13 environment.")
    if platform.system() != "Linux":
        raise RuntimeError(
            "ML runtime requires a compatible Linux environment."
        )

    registry = get_model_registry()

    registry.load()

    status = registry.get_status()

    logger.info(
        "ML runtime initialized: model_version=%s, load_count=%s",
        status["model_version"],
        status["load_count"],
    )

    return status


def get_ml_runtime_status() -> dict:
    """Return the current process-local ML registry status."""

    registry = get_model_registry()

    return {
        "platform": platform.system(),
        "runtime_supported": platform.system() == "Linux",
        **registry.get_status(),
    }


def shutdown_ml_runtime() -> None:
    """Release loaded ML registry artifacts."""

    registry = get_model_registry()

    registry.clear()

    logger.info("ML runtime shutdown completed")