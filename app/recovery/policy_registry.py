"""Manage recovery artifacts and isolated policy states."""

import logging

from copy import deepcopy
from datetime import datetime, timezone
from threading import RLock
from typing import Any

from app.recovery.policy_loader import (
    RecoveryArtifacts,
    load_recovery_artifacts,
    require_linux_runtime,
)


logger = logging.getLogger(__name__)


class RecoveryPolicyRegistry:

    def __init__(self):

        self._lock = RLock()

        self._artifacts: RecoveryArtifacts | None = None

        self._loaded_at: datetime | None = None

        self._load_count = 0

    def load(self) -> None:

        require_linux_runtime()

        with self._lock:

            if self._artifacts is not None:

                return

            artifacts = load_recovery_artifacts()

            self._artifacts = artifacts

            self._loaded_at = datetime.now(
                timezone.utc
            )

            self._load_count += 1

            logger.info(
                "Recovery policy loaded: version=%s",
                artifacts.policy_version,
            )

    def get_artifacts(self) -> RecoveryArtifacts:

        require_linux_runtime()

        with self._lock:

            if self._artifacts is None:

                raise RuntimeError(
                    "Recovery policy is not loaded."
                )

            return deepcopy(self._artifacts)

    def create_state(self) -> dict[str, Any]:

        require_linux_runtime()

        from app.recovery.posterior_state import (
            copy_policy_state,
        )

        with self._lock:

            if self._artifacts is None:

                raise RuntimeError(
                    "Recovery policy is not loaded."
                )

            return copy_policy_state(
                self._artifacts.initial_state
            )

    def get_configuration(
        self,
        name: str,
    ) -> dict[str, Any]:

        require_linux_runtime()

        with self._lock:

            if self._artifacts is None:

                raise RuntimeError(
                    "Recovery policy is not loaded."
                )

            configurations = (
                self._artifacts.configurations
            )

            if name not in configurations:

                raise KeyError(
                    f"Unknown recovery configuration: {name}"
                )

            return deepcopy(
                configurations[name]
            )

    def get_status(self) -> dict[str, Any]:

        with self._lock:

            artifacts = self._artifacts

            return {
                "status": (
                    "LOADED"
                    if artifacts is not None
                    else "NOT_LOADED"
                ),
                "artifact_version": (
                    artifacts.artifact_version
                    if artifacts
                    else None
                ),
                "model_version": (
                    artifacts.model_version
                    if artifacts
                    else None
                ),
                "policy_version": (
                    artifacts.policy_version
                    if artifacts
                    else None
                ),
                "algorithm": (
                    artifacts.algorithm
                    if artifacts
                    else None
                ),
                "number_of_actions": (
                    len(artifacts.recovery_actions)
                    if artifacts
                    else 0
                ),
                "number_of_learnable_actions": (
                    len(artifacts.learnable_actions)
                    if artifacts
                    else 0
                ),
                "number_of_classes": (
                    len(artifacts.class_names)
                    if artifacts
                    else 0
                ),
                "number_of_configurations": (
                    len(artifacts.configurations)
                    if artifacts
                    else 0
                ),
                "loaded_at": (
                    self._loaded_at.isoformat()
                    if self._loaded_at
                    else None
                ),
                "load_count": self._load_count,
                "simulation_only": True,
                "execution_authorized": False,
                "automatic_payment_retry_allowed": False,
                "deployment_status": "NOT_APPROVED",
            }

    def clear(self) -> None:

        with self._lock:

            self._artifacts = None

            self._loaded_at = None

            logger.info(
                "Recovery policy registry cleared"
            )

    def reload(self) -> None:

        require_linux_runtime()

        with self._lock:

            artifacts = load_recovery_artifacts()

            self._artifacts = artifacts

            self._loaded_at = datetime.now(
                timezone.utc
            )

            self._load_count += 1


_recovery_policy_registry = RecoveryPolicyRegistry()


def get_recovery_policy_registry() -> RecoveryPolicyRegistry:

    return _recovery_policy_registry