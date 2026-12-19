
"""Shared fixtures for model and recovery testing."""

import hashlib

from copy import deepcopy
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.core.paths import (
    PROJECT_ROOT,
    APP_DIR,
    DATA_DIR,
    ARTIFACTS_DIR,
    NOTEBOOKS_DIR,
    MODEL_PATH,
    PREPROCESSOR_PATH,
    LABEL_ENCODER_PATH,
    CALIBRATOR_PATH,
    CALIBRATION_CONFIG_PATH,
    CONFIDENCE_POLICY_PATH,
    FEATURE_METADATA_PATH,
    SHAP_PIPELINE_PATH,
)

from app.core.constants import FAILURE_CAUSES

from app.recovery.action_space import (
    FAILURE_CAUSE_ACTION_MAPPING,
)

from app.recovery.posterior_state import (
    create_policy_state,
)

from app.simulation.outcome_simulator import (
    SIMULATION_ACTIONS,
)

from app.simulation.scenario_manager import (
    ScenarioManager,
)


def calculate_file_checksum(path):
    """Calculate a file checksum without modifying it."""

    checksum = hashlib.sha256()

    with Path(path).open("rb") as file:

        for chunk in iter(
            lambda: file.read(1024 * 1024),
            b"",
        ):

            checksum.update(chunk)

    return checksum.hexdigest()


def capture_directory_checksums(directory):
    """Capture checksums of existing project files."""

    return {
        str(path): calculate_file_checksum(path)

        for path in directory.rglob("*")

        if path.is_file()
        and "__pycache__" not in path.parts
        and ".ipynb_checkpoints" not in path.parts
        and path.suffix != ".pyc"
    }


@pytest.fixture(scope="session")
def project_root():
    """Return the project root directory."""

    return PROJECT_ROOT


@pytest.fixture(scope="session")
def required_artifact_paths():
    """Return required diagnosis artifacts."""

    return (
        MODEL_PATH,
        PREPROCESSOR_PATH,
        LABEL_ENCODER_PATH,
        CALIBRATOR_PATH,
        CALIBRATION_CONFIG_PATH,
        CONFIDENCE_POLICY_PATH,
        FEATURE_METADATA_PATH,
        SHAP_PIPELINE_PATH,
    )


@pytest.fixture(scope="session")
def protected_directories():
    """Return directories protected during testing."""

    return (
        APP_DIR,
        DATA_DIR,
        ARTIFACTS_DIR,
        NOTEBOOKS_DIR,
        PROJECT_ROOT / "scripts",
    )


@pytest.fixture(scope="session", autouse=True)
def protect_project_files(protected_directories):
    """Detect unintended changes during the test session."""

    before = {
        str(directory): capture_directory_checksums(
            directory
        )

        for directory in protected_directories
    }

    yield

    after = {
        str(directory): capture_directory_checksums(
            directory
        )

        for directory in protected_directories
    }

    changes = []

    for directory in before:

        original = before[directory]

        current = after[directory]

        paths = set(original) | set(current)

        for path in sorted(paths):

            if original.get(path) != current.get(path):

                changes.append(path)

    assert not changes, (
        "Protected project files changed:\n"
        + "\n".join(changes)
    )


@pytest.fixture
def random_seed():
    """Return a reproducible test seed."""

    return 42


@pytest.fixture
def random_generator(random_seed):
    """Create an independent random generator."""

    return np.random.default_rng(random_seed)


@pytest.fixture
def payment_features():
    """Return valid raw diagnosis features."""

    return {
        "error_source": "customer",
        "error_step": "payment_authentication",
        "error_reason": "authentication_failed",
        "payment_method": "card",
        "amount_bucket": "small",
        "hour_of_day": 17,
        "day_of_week": 0,
        "bank_success_rate_1h": 0.8067,
        "bank_failure_count_1h": 1,
        "method_success_rate_1h": 0.7513,
        "customer_success_rate_30d": 0.995,
        "customer_failure_count_7d": 0,
        "is_month_end": True,
        "is_maintenance_window": False,
    }


@pytest.fixture
def payment_context():
    """Return a valid recovery context."""

    return {
        "predicted_cause": "NETWORK_TRANSIENT",
        "payment_method": "card",
        "amount": 1000.0,
        "bank_success_rate_1h": 0.92,
        "customer_success_rate_30d": 0.78,
        "attempt_number": 1,
    }


@pytest.fixture
def operational_context():
    """Return permitted synthetic recovery conditions."""

    return {
        "payment_status": "FAILED",
        "amount": 1000.0,
        "attempt_number": 1,
        "previous_attempt_resolved": True,
        "retry_authorized": True,
        "gateway_retry_allowed": True,
        "customer_contact_allowed": True,
        "bank_available": True,
    }


@pytest.fixture
def high_confidence_diagnosis():
    """Return a synthetic accepted diagnosis."""

    return {
        "predicted_cause": "NETWORK_TRANSIENT",
        "confidence": 0.99,
        "confidence_level": "HIGH",
        "diagnosis_status": "ACCEPTED",
        "explanation_status": "AVAILABLE",
        "confidence_verified": True,
        "confidence_source": "SYNTHETIC_TEST_FIXTURE",
        "recovery_policy_allowed": True,
        "manual_review_required": False,
        "automatic_payment_retry_allowed": False,
        "simulation_only": True,
    }


@pytest.fixture
def low_confidence_diagnosis(
    high_confidence_diagnosis,
):
    """Return a synthetic low-confidence diagnosis."""

    diagnosis = deepcopy(
        high_confidence_diagnosis
    )

    diagnosis.update({
        "confidence": 0.40,
        "confidence_level": "LOW",
        "diagnosis_status": "MANUAL_REVIEW_REQUIRED",
        "recovery_policy_allowed": False,
        "manual_review_required": True,
    })

    return diagnosis


@pytest.fixture
def policy_state():
    """Create an independent recovery learning state."""

    return create_policy_state()


@pytest.fixture
def policy_state_factory():
    """Provide a factory for independent policy states."""

    return create_policy_state


@pytest.fixture
def eligible_actions():
    """Return eligible network recovery actions."""

    return [
        "IMMEDIATE_RETRY",
        "DELAYED_RETRY",
        "NOTIFY_CUSTOMER",
    ]


@pytest.fixture
def successful_feedback():
    """Return a successful synthetic recovery outcome."""

    return {
        "decision_id": "TEST-DECISION-001",
        "recovery_success": 1,
        "recovered_amount": 1000.0,
        "recovery_cost": 2.0,
        "recovery_time_minutes": 10.0,
    }


@pytest.fixture
def failed_feedback():
    """Return an unsuccessful synthetic recovery outcome."""

    return {
        "decision_id": "TEST-DECISION-002",
        "recovery_success": 0,
        "recovered_amount": 0.0,
        "recovery_cost": 2.0,
        "recovery_time_minutes": 1440.0,
    }


@pytest.fixture
def simulation_config():
    """Return isolated synthetic test configuration."""

    return {
        "natural_recovery_probability": 0.05,
        "manual_review_probability": 0.20,
        "default_compatible_probability": 0.30,
        "probability_shift": 0.0,
        "cost_multiplier": 1.0,
        "duration_multiplier": 1.0,
        "observation_horizon_minutes": 1440,
    }


@pytest.fixture
def cause_probabilities():
    """Return synthetic recovery probabilities."""

    return {
        cause: {
            action: 0.60

            for action in
            FAILURE_CAUSE_ACTION_MAPPING[cause]

            if action not in (
                "MANUAL_REVIEW",
                "STOP_RETRY",
            )
        }

        for cause in FAILURE_CAUSES
    }


@pytest.fixture
def action_parameters():
    """Return synthetic recovery action parameters."""

    parameters = {
        action: {
            "cost": 2.0,
            "duration": 15.0,
        }

        for action in SIMULATION_ACTIONS
    }

    for action in ("NO_ACTION", "STOP_RETRY"):

        parameters[action] = {
            "cost": 0.0,
            "duration": 0.0,
        }

    return parameters


@pytest.fixture
def rule_preferences():
    """Return synthetic baseline action preferences."""

    return {
        cause: tuple(
            FAILURE_CAUSE_ACTION_MAPPING[cause]
        )

        for cause in FAILURE_CAUSES
    }


@pytest.fixture
def scenario_manager(
    simulation_config,
    cause_probabilities,
    action_parameters,
):
    """Create an independent scenario manager."""

    return ScenarioManager(
        base_config=simulation_config,
        cause_probabilities=cause_probabilities,
        action_parameters=action_parameters,
    )


@pytest.fixture(scope="session")
def original_configuration():
    """Load the original notebook simulation configuration."""

    from scripts.verify_simulation_pipeline import (
        load_original_configuration,
    )

    return load_original_configuration()


@pytest.fixture
def original_scenario_manager(
    original_configuration,
):
    """Return an isolated original scenario manager."""

    manager, _ = original_configuration

    return deepcopy(manager)


@pytest.fixture
def original_rule_preferences(
    original_configuration,
):
    """Return isolated original rule preferences."""

    _, preferences = original_configuration

    return deepcopy(preferences)


@pytest.fixture(scope="session")
def recovery_dataset_path():
    """Return the original recovery dataset path."""

    return (
        DATA_DIR
        / "recovery"
        / "recovery_outcomes.csv"
    )


@pytest.fixture(scope="session")
def original_recovery_dataset(
    recovery_dataset_path,
):
    """Load the original recovery dataset once."""

    return pd.read_csv(recovery_dataset_path)


@pytest.fixture
def recovery_dataset(
    original_recovery_dataset,
):
    """Return an independent recovery dataset."""

    return original_recovery_dataset.copy(
        deep=True
    )


@pytest.fixture
def benchmark_episodes():
    """Create a small synthetic benchmark dataset."""

    count = 20

    return pd.DataFrame({
        "payment_id": [
            f"test-payment-{index}"
            for index in range(count)
        ],
        "decision_id": [
            f"test-decision-{index}"
            for index in range(count)
        ],
        "payment_method": ["card"] * count,
        "amount": [
            1000.0 + index
            for index in range(count)
        ],
        "predicted_cause": [
            FAILURE_CAUSES[
                index % len(FAILURE_CAUSES)
            ]

            for index in range(count)
        ],
        "diagnosis_confidence": [0.95] * count,
        "bank_success_rate_1h": [0.90] * count,
        "customer_success_rate_30d": [0.80] * count,
        "attempt_number": [1] * count,
        "decision_timestamp": pd.date_range(
            "2025-01-01",
            periods=count,
            freq="min",
            tz="UTC",
        ),
    })
