
"""Verify the testing environment and shared fixtures."""

import sys
import importlib
import importlib.metadata

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.core.constants import (
    FAILURE_CAUSES,
    RAW_FEATURE_COUNT,
)

from app.recovery.posterior_state import (
    validate_policy_state,
)

from app.recovery.safety_policy import (
    evaluate_safety,
)

from app.simulation.benchmark import (
    prepare_benchmark_episodes,
)

from app.simulation.baseline_strategies import (
    validate_rule_preferences,
)


REQUIRED_PACKAGES = (
    "numpy",
    "pandas",
    "scikit-learn",
    "scipy",
    "xgboost",
    "shap",
    "joblib",
    "cloudpickle",
    "pytest",
    "pytest-cov",
)


REQUIRED_MODULES = (
    "app.core.paths",
    "app.core.constants",
    "app.ml.diagnosis_pipeline",
    "app.recovery.action_space",
    "app.recovery.safety_policy",
    "app.recovery.context_builder",
    "app.recovery.posterior_state",
    "app.recovery.thompson_sampling",
    "app.recovery.feedback",
    "app.recovery.recovery_policy",
    "app.recovery.recovery_pipeline",
    "app.simulation.transaction_generator",
    "app.simulation.failure_simulator",
    "app.simulation.outcome_simulator",
    "app.simulation.scenario_manager",
    "app.simulation.baseline_strategies",
    "app.simulation.benchmark",
)


@pytest.mark.unit
def test_python_version():
    """Verify the required Python version."""

    assert sys.version_info[:2] == (3, 13)


@pytest.mark.unit
def test_virtual_environment():
    """Verify an active Python virtual environment."""

    assert sys.prefix != sys.base_prefix


@pytest.mark.unit
def test_linux_environment():
    """Verify the supported Linux runtime."""

    assert sys.platform.startswith("linux")


@pytest.mark.unit
@pytest.mark.parametrize(
    "package",
    REQUIRED_PACKAGES,
)
def test_required_package(package):
    """Verify required package installation."""

    version = importlib.metadata.version(
        package
    )

    assert isinstance(version, str)

    assert version.strip()


@pytest.mark.unit
@pytest.mark.parametrize(
    "module",
    REQUIRED_MODULES,
)
def test_required_module_import(module):
    """Verify application module imports."""

    imported = importlib.import_module(
        module
    )

    assert imported is not None


@pytest.mark.unit
def test_project_root(project_root):
    """Verify the project root directory."""

    assert isinstance(project_root, Path)

    assert project_root.is_dir()

    assert (project_root / "app").is_dir()

    assert (project_root / "tests").is_dir()


@pytest.mark.unit
@pytest.mark.parametrize(
    "directory",
    (
        "app",
        "artifacts",
        "data",
        "notebooks",
        "scripts",
        "tests",
    ),
)
def test_project_directory(
    project_root,
    directory,
):
    """Verify required project directories."""

    assert (
        project_root / directory
    ).is_dir()


@pytest.mark.unit
def test_required_artifacts(
    required_artifact_paths,
):
    """Verify required artifact availability."""

    assert len(required_artifact_paths) == 8

    for path in required_artifact_paths:

        assert path.is_file(), (
            f"Missing artifact: {path}"
        )

        assert path.stat().st_size > 0, (
            f"Empty artifact: {path}"
        )


@pytest.mark.unit
def test_failure_cause_configuration():
    """Verify the supported failure causes."""

    assert len(FAILURE_CAUSES) == 7

    assert len(set(FAILURE_CAUSES)) == 7


@pytest.mark.unit
def test_payment_features_fixture(
    payment_features,
):
    """Verify raw feature fixture structure."""

    assert len(payment_features) == RAW_FEATURE_COUNT

    assert len(payment_features) == 14

    assert payment_features["payment_method"] == "card"

    assert (
        0 <= payment_features["bank_success_rate_1h"] <= 1
    )

    assert isinstance(
        payment_features["is_month_end"],
        bool,
    )


@pytest.mark.unit
def test_payment_context_fixture(
    payment_context,
):
    """Verify recovery context fixture."""

    assert len(payment_context) == 6

    assert (
        payment_context["predicted_cause"]
        in FAILURE_CAUSES
    )

    assert payment_context["amount"] > 0

    assert payment_context["attempt_number"] == 1


@pytest.mark.unit
def test_operational_context_fixture(
    operational_context,
):
    """Verify operational fixture structure."""

    assert (
        operational_context["payment_status"]
        == "FAILED"
    )

    assert (
        operational_context["previous_attempt_resolved"]
        is True
    )

    assert (
        operational_context["retry_authorized"]
        is True
    )

    assert (
        operational_context["gateway_retry_allowed"]
        is True
    )


@pytest.mark.unit
@pytest.mark.safety
def test_high_confidence_fixture(
    high_confidence_diagnosis,
    operational_context,
):
    """Verify accepted diagnosis fixture behavior."""

    result = evaluate_safety(
        high_confidence_diagnosis,
        operational_context,
    )

    assert (
        result["routing_status"]
        == "RECOVERY_POLICY_EVALUATION"
    )

    assert result["eligible_actions"]

    assert (
        result["automatic_payment_retry_allowed"]
        is False
    )


@pytest.mark.unit
@pytest.mark.safety
def test_low_confidence_fixture(
    low_confidence_diagnosis,
    operational_context,
):
    """Verify low-confidence safety routing."""

    result = evaluate_safety(
        low_confidence_diagnosis,
        operational_context,
    )

    assert result["eligible_actions"] == [
        "MANUAL_REVIEW"
    ]

    assert (
        result["automatic_payment_retry_allowed"]
        is False
    )


@pytest.mark.unit
def test_initial_policy_state(policy_state):
    """Verify an empty recovery learning state."""

    validate_policy_state(policy_state)

    assert policy_state["posteriors"] == {}

    assert policy_state["pending_decisions"] == {}

    assert policy_state["processed_feedback"] == {}

    assert policy_state["total_decisions"] == 0

    assert policy_state["total_feedback"] == 0

    assert policy_state["total_learning_updates"] == 0


@pytest.mark.unit
def test_policy_state_isolation(
    policy_state_factory,
):
    """Verify independent policy state creation."""

    first = policy_state_factory()

    second = policy_state_factory()

    assert first == second

    assert first is not second

    assert (
        first["posteriors"]
        is not second["posteriors"]
    )

    first["total_decisions"] = 100

    assert second["total_decisions"] == 0

    validate_policy_state(second)


@pytest.mark.unit
def test_random_generator_reproducibility(
    random_generator,
    random_seed,
):
    """Verify deterministic random generation."""

    expected = np.random.default_rng(
        random_seed
    )

    assert np.array_equal(
        random_generator.random(100),
        expected.random(100),
    )


@pytest.mark.unit
def test_successful_feedback_fixture(
    successful_feedback,
):
    """Verify successful feedback fixture values."""

    assert (
        successful_feedback["recovery_success"]
        == 1
    )

    assert (
        successful_feedback["recovered_amount"]
        == 1000.0
    )

    assert successful_feedback["recovery_cost"] >= 0


@pytest.mark.unit
def test_failed_feedback_fixture(
    failed_feedback,
):
    """Verify failed feedback fixture values."""

    assert failed_feedback["recovery_success"] == 0

    assert failed_feedback["recovered_amount"] == 0

    assert failed_feedback["recovery_cost"] >= 0


@pytest.mark.unit
@pytest.mark.simulation
def test_scenario_manager_fixture(
    scenario_manager,
    simulation_config,
):
    """Verify scenario manager configuration."""

    assert (
        scenario_manager.get_configuration()
        == simulation_config
    )

    assert (
        scenario_manager.get_registered_scenarios()
        == ["baseline"]
    )


@pytest.mark.unit
@pytest.mark.simulation
def test_scenario_configuration_isolation(
    scenario_manager,
):
    """Verify scenario configuration isolation."""

    configuration = (
        scenario_manager.get_configuration()
    )

    configuration["cost_multiplier"] = 999

    assert (
        scenario_manager.get_configuration()[
            "cost_multiplier"
        ]
        == 1.0
    )


@pytest.mark.unit
def test_rule_preferences_fixture(
    rule_preferences,
):
    """Verify baseline preference fixture."""

    normalized = validate_rule_preferences(
        rule_preferences
    )

    assert set(normalized) == set(FAILURE_CAUSES)


@pytest.mark.regression
@pytest.mark.simulation
def test_original_configuration_available(
    original_scenario_manager,
    original_rule_preferences,
):
    """Verify original notebook configuration loading."""

    configuration = (
        original_scenario_manager.get_configuration()
    )

    assert configuration

    normalized = validate_rule_preferences(
        original_rule_preferences
    )

    assert set(normalized) == set(FAILURE_CAUSES)

    assert (
        "DELAYED_RETRY"
        in normalized["AUTH_TIMEOUT"]
    )


@pytest.mark.regression
def test_original_recovery_dataset(
    recovery_dataset,
):
    """Verify original recovery dataset availability."""

    assert isinstance(
        recovery_dataset,
        pd.DataFrame,
    )

    assert not recovery_dataset.empty

    prepared = prepare_benchmark_episodes(
        recovery_dataset
    )

    assert len(prepared) >= 200

    assert prepared["payment_id"].is_unique


@pytest.mark.unit
def test_recovery_dataset_isolation(
    recovery_dataset,
    original_recovery_dataset,
):
    """Verify original recovery data isolation."""

    assert recovery_dataset.equals(
        original_recovery_dataset
    )

    assert (
        recovery_dataset
        is not original_recovery_dataset
    )

    original_amount = (
        original_recovery_dataset.iloc[0]["amount"]
    )

    column_index = (
        recovery_dataset.columns.get_loc("amount")
    )

    recovery_dataset.iat[
        0,
        column_index,
    ] = -999

    assert (
        original_recovery_dataset.iloc[0]["amount"]
        == original_amount
    )


@pytest.mark.unit
@pytest.mark.simulation
def test_benchmark_episode_fixture(
    benchmark_episodes,
):
    """Verify synthetic benchmark fixture."""

    prepared = prepare_benchmark_episodes(
        benchmark_episodes
    )

    assert len(prepared) == 20

    assert prepared["payment_id"].is_unique

    assert prepared["decision_id"].is_unique

    assert prepared["predicted_cause"].nunique() == 7


@pytest.mark.unit
def test_temporary_directory(tmp_path):
    """Verify isolated temporary file creation."""

    path = tmp_path / "test_output.txt"

    path.write_text(
        "isolated test output",
        encoding="utf-8",
    )

    assert path.is_file()

    assert path.read_text(
        encoding="utf-8"
    ) == "isolated test output"
