
"""Manage reusable machine learning model instances."""

from datetime import datetime, timezone
from threading import RLock
from typing import Any

from app.core.constants import (
    SIMULATION_ONLY,
    AUTOMATIC_PAYMENT_RETRY_ALLOWED,
    EXECUTION_AUTHORIZED,
    DEPLOYMENT_STATUS,
)

from app.ml.model_loader import (
    ModelArtifacts,
    load_model_artifacts,
)


class ModelRegistry:
    """Manage the model lifecycle within a Python process."""

    def __init__(self) -> None:
        self._artifacts: ModelArtifacts | None = None
        self._loaded_at: str | None = None
        self._load_count = 0
        self._lock = RLock()

    @property
    def is_loaded(self) -> bool:
        """Return whether the model bundle is available."""

        with self._lock:
            return self._artifacts is not None

    def load(self) -> ModelArtifacts:
        """Load the model bundle only when required."""

        with self._lock:
            if self._artifacts is None:
                artifacts = load_model_artifacts()

                self._artifacts = artifacts

                self._loaded_at = datetime.now(
                    timezone.utc
                ).isoformat()

                self._load_count += 1

            return self._artifacts

    def get_artifacts(self) -> ModelArtifacts:
        """Return the reusable model bundle."""

        return self.load()

    def get_model(self) -> Any:
        """Return the trained classifier."""

        return self.get_artifacts().model

    def get_preprocessor(self) -> Any:
        """Return the fitted preprocessor."""

        return self.get_artifacts().preprocessor

    def get_label_encoder(self) -> Any:
        """Return the fitted label encoder."""

        return self.get_artifacts().label_encoder

    def get_calibrator(self) -> Any:
        """Return the selected probability calibrator."""

        return self.get_artifacts().calibrator

    def get_shap_pipeline(self) -> dict[str, Any]:
        """Return the saved SHAP explanation pipeline."""

        return self.get_artifacts().shap_pipeline

    def reload(self) -> ModelArtifacts:
        """Replace the bundle after successful validation."""

        with self._lock:
            artifacts = load_model_artifacts()

            self._artifacts = artifacts

            self._loaded_at = datetime.now(
                timezone.utc
            ).isoformat()

            self._load_count += 1

            return artifacts

    def clear(self) -> None:
        """Remove the registry reference to loaded artifacts."""

        with self._lock:
            self._artifacts = None
            self._loaded_at = None

    def get_status(self) -> dict[str, Any]:
        """Return model lifecycle and safety information."""

        with self._lock:
            artifacts = self._artifacts

            return {
                "status": (
                    "LOADED"
                    if artifacts is not None
                    else "NOT_LOADED"
                ),

                "model_name": (
                    artifacts.model_metadata["model_name"]
                    if artifacts is not None
                    else None
                ),

                "model_version": (
                    artifacts.config.model_version
                    if artifacts is not None
                    else None
                ),

                "calibration_method": (
                    artifacts.config.calibration_method
                    if artifacts is not None
                    else None
                ),

                "number_of_classes": (
                    artifacts.config.number_of_classes
                    if artifacts is not None
                    else None
                ),

                "loaded_at": self._loaded_at,
                "load_count": self._load_count,

                "simulation_only": SIMULATION_ONLY,

                "automatic_payment_retry_allowed": (
                    AUTOMATIC_PAYMENT_RETRY_ALLOWED
                ),

                "execution_authorized": EXECUTION_AUTHORIZED,
                "deployment_status": DEPLOYMENT_STATUS,
            }


# Shared registry instance
model_registry = ModelRegistry()


def get_model_registry() -> ModelRegistry:
    """Return the shared model registry."""

    return model_registry
