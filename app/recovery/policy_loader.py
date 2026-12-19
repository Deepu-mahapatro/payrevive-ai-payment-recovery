"""Load and validate trusted recovery policy artifacts."""

import hashlib
import json
import platform

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"

METADATA_DIR = ARTIFACTS_DIR / "metadata"

MODEL_DIR = ARTIFACTS_DIR / "models"


MANIFEST_PATH = (
    METADATA_DIR / "recovery_artifact_manifest.json"
)

EXPECTED_MANIFEST_SHA256 = (
    "34c1bc00a3af51bade375cf2957fcbf158"
    "5c337bbb55ff9594b5453c53629985"
)

EXPECTED_ARTIFACT_VERSION = "1.0.0"

EXPECTED_MODEL_VERSION = "1.0.0"

EXPECTED_POLICY_VERSION = "1.0.0"

EXPECTED_ALGORITHM = (
    "CONTEXT_AWARE_ENHANCED_THOMPSON_SAMPLING"
)


CONFIGURATION_FILES = (
    "recovery_action_mapping.json",
    "recovery_context_config.json",
    "recovery_policy_config.json",
    "recovery_safety_policy.json",
    "recovery_simulation_config.json",
    "recovery_integration_contract.json",
    "recovery_metadata.json",
)


REQUIRED_FUNCTIONS = (
    "create_policy_state",
    "evaluate_safety",
    "build_context",
    "get_action_posterior",
    "calculate_posterior_statistics",
    "select_action",
    "register_decision",
    "validate_feedback",
    "update_feedback",
    "make_recovery_decision",
    "diagnose_and_recommend_recovery",
)


class RecoveryArtifactError(RuntimeError):
    """Represent an invalid recovery artifact."""


@dataclass(frozen=True, slots=True)
class RecoveryArtifacts:

    artifact_version: str

    model_version: str

    policy_version: str

    algorithm: str

    recovery_actions: tuple[str, ...]

    learnable_actions: tuple[str, ...]

    class_names: tuple[str, ...]

    configurations: dict[str, Any]

    initial_state: dict[str, Any]

    manifest_sha256: str

    simulation_only: bool

    execution_authorized: bool

    automatic_payment_retry_allowed: bool

    deployment_status: str


def require_linux_runtime() -> None:

    if platform.system() != "Linux":

        raise RuntimeError(
            "Recovery runtime requires a compatible "
            "Linux environment."
        )


def calculate_checksum(path: Path) -> str:

    digest = hashlib.sha256()

    with path.open("rb") as file:

        for block in iter(
            lambda: file.read(1024 * 1024),
            b"",
        ):

            digest.update(block)

    return digest.hexdigest()


def read_json(path: Path) -> dict[str, Any]:

    if not path.is_file():

        raise RecoveryArtifactError(
            f"Missing configuration: {path.name}"
        )

    try:

        with path.open(
            "r",
            encoding="utf-8",
        ) as file:

            payload = json.load(file)

    except (OSError, ValueError) as error:

        raise RecoveryArtifactError(
            f"Invalid JSON configuration: {path.name}"
        ) from error

    if not isinstance(payload, dict):

        raise RecoveryArtifactError(
            f"Invalid configuration structure: {path.name}"
        )

    return payload


def load_manifest() -> dict[str, Any]:

    if not MANIFEST_PATH.is_file():

        raise RecoveryArtifactError(
            "Recovery artifact manifest is missing."
        )

    actual_hash = calculate_checksum(
        MANIFEST_PATH
    )

    if actual_hash != EXPECTED_MANIFEST_SHA256:

        raise RecoveryArtifactError(
            "Recovery manifest checksum mismatch."
        )

    manifest = read_json(MANIFEST_PATH)

    expected_versions = {
        "artifact_version": EXPECTED_ARTIFACT_VERSION,
        "model_version": EXPECTED_MODEL_VERSION,
        "policy_version": EXPECTED_POLICY_VERSION,
    }

    for field, expected in expected_versions.items():

        if manifest.get(field) != expected:

            raise RecoveryArtifactError(
                f"Invalid manifest version: {field}"
            )

    if manifest.get("simulation_only") is not True:

        raise RecoveryArtifactError(
            "Manifest simulation restriction is invalid."
        )

    if manifest.get("deployment_status") != "NOT_APPROVED":

        raise RecoveryArtifactError(
            "Manifest deployment status is invalid."
        )

    return manifest


def verify_manifest_files(
    manifest: dict[str, Any],
) -> set[Path]:

    categories = (
        "recovery_artifacts",
        "analysis_reports",
        "visualizations",
        "recovery_metadata",
        "model_dependencies",
    )

    verified_paths = set()

    for category in categories:

        entries = manifest.get(category)

        if not isinstance(entries, dict):

            raise RecoveryArtifactError(
                f"Missing manifest category: {category}"
            )

        for name, entry in entries.items():

            if not isinstance(entry, dict):

                raise RecoveryArtifactError(
                    f"Invalid manifest entry: {name}"
                )

            path = (
                PROJECT_ROOT / entry["path"]
            ).resolve()

            if not path.is_relative_to(
                PROJECT_ROOT.resolve()
            ):

                raise RecoveryArtifactError(
                    f"Invalid artifact path: {name}"
                )

            if not path.is_file():

                raise RecoveryArtifactError(
                    f"Missing artifact: {name}"
                )

            if path.stat().st_size != entry["size_bytes"]:

                raise RecoveryArtifactError(
                    f"Artifact size mismatch: {name}"
                )

            if calculate_checksum(path) != entry["sha256"]:

                raise RecoveryArtifactError(
                    f"Artifact checksum mismatch: {name}"
                )

            verified_paths.add(path)

    return verified_paths


def require_verified_path(
    path: Path,
    verified_paths: set[Path],
) -> None:

    if path.resolve() not in verified_paths:

        raise RecoveryArtifactError(
            f"Artifact not verified by manifest: {path.name}"
        )


def load_configurations(
    verified_paths: set[Path],
) -> dict[str, Any]:

    configurations = {}

    for filename in CONFIGURATION_FILES:

        path = METADATA_DIR / filename

        require_verified_path(
            path,
            verified_paths,
        )

        configurations[path.stem] = read_json(path)

    return configurations


def load_pickle(
    path: Path,
    verified_paths: set[Path],
) -> Any:

    require_linux_runtime()

    require_verified_path(
        path,
        verified_paths,
    )

    import cloudpickle

    with path.open("rb") as file:

        return cloudpickle.load(file)


def validate_pipeline(
    pipeline: dict[str, Any],
) -> None:

    from app.core.constants import FAILURE_CAUSES

    from app.recovery.action_space import (
        RECOVERY_ACTIONS,
        LEARNABLE_ACTIONS,
        RECOVERY_POLICY_VERSION,
    )

    if not isinstance(pipeline, dict):

        raise RecoveryArtifactError(
            "Invalid recovery pipeline structure."
        )

    expected_values = {
        "artifact_version": EXPECTED_ARTIFACT_VERSION,
        "model_version": EXPECTED_MODEL_VERSION,
        "policy_version": RECOVERY_POLICY_VERSION,
        "algorithm": EXPECTED_ALGORITHM,
        "deployment_status": "NOT_APPROVED",
    }

    for field, expected in expected_values.items():

        if pipeline.get(field) != expected:

            raise RecoveryArtifactError(
                f"Invalid recovery pipeline field: {field}"
            )

    expected_flags = {
        "simulation_only": True,
        "execution_authorized": False,
        "automatic_payment_retry_allowed": False,
    }

    for field, expected in expected_flags.items():

        if pipeline.get(field) is not expected:

            raise RecoveryArtifactError(
                f"Unsafe recovery pipeline field: {field}"
            )

    expected_mappings = {
        "class_names": FAILURE_CAUSES,
        "recovery_actions": RECOVERY_ACTIONS,
        "learnable_actions": LEARNABLE_ACTIONS,
    }

    for field, expected in expected_mappings.items():

        actual = pipeline.get(field)

        if not isinstance(
            actual,
            (list, tuple, set, dict),
        ):

            raise RecoveryArtifactError(
                f"Invalid mapping: {field}"
            )

        if (
            len(actual) != len(expected)
            or set(actual) != set(expected)
        ):

            raise RecoveryArtifactError(
                f"Recovery mapping mismatch: {field}"
            )

    for name in REQUIRED_FUNCTIONS:

        if not callable(pipeline.get(name)):

            raise RecoveryArtifactError(
                f"Missing recovery function: {name}"
            )


def validate_initial_state(
    initial_state: dict[str, Any],
) -> None:

    from app.recovery.posterior_state import (
        create_policy_state,
        validate_policy_state,
    )

    validate_policy_state(
        initial_state,
        deep=True,
    )

    expected_state = create_policy_state()

    if initial_state != expected_state:

        raise RecoveryArtifactError(
            "Initial recovery state is not clean."
        )


def load_recovery_artifacts() -> RecoveryArtifacts:

    require_linux_runtime()

    manifest = load_manifest()

    verified_paths = verify_manifest_files(
        manifest
    )

    configurations = load_configurations(
        verified_paths
    )

    pipeline = load_pickle(
        MODEL_DIR / "recovery_policy_pipeline.pkl",
        verified_paths,
    )

    validate_pipeline(pipeline)

    initial_state = load_pickle(
        MODEL_DIR / "recovery_initial_state.pkl",
        verified_paths,
    )

    validate_initial_state(initial_state)

    fresh_state = pipeline["create_policy_state"]()

    validate_initial_state(fresh_state)

    if fresh_state != initial_state:

        raise RecoveryArtifactError(
            "Saved and generated policy states differ."
        )

    return RecoveryArtifacts(
        artifact_version=pipeline["artifact_version"],
        model_version=pipeline["model_version"],
        policy_version=pipeline["policy_version"],
        algorithm=pipeline["algorithm"],
        recovery_actions=tuple(
            pipeline["recovery_actions"]
        ),
        learnable_actions=tuple(
            pipeline["learnable_actions"]
        ),
        class_names=tuple(
            pipeline["class_names"]
        ),
        configurations=deepcopy(configurations),
        initial_state=deepcopy(initial_state),
        manifest_sha256=EXPECTED_MANIFEST_SHA256,
        simulation_only=True,
        execution_authorized=False,
        automatic_payment_retry_allowed=False,
        deployment_status="NOT_APPROVED",
    )