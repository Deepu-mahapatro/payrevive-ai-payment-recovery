
"""Verify standalone simulation command-line interfaces."""

import json
import subprocess
import sys

import pandas as pd
import pytest

from app.core.paths import PROJECT_ROOT


def execute_module(module, *arguments):
    command = [
        sys.executable,
        "-B",
        "-m",
        module,
        *map(str, arguments),
    ]

    return subprocess.run(
        command,
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


def assert_success(result):
    assert result.returncode == 0, (
        f"\nSTDOUT:\n{result.stdout}"
        f"\nSTDERR:\n{result.stderr}"
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    "module",
    [
        "scripts.generate_synthetic_transactions",
        "scripts.run_failure_simulation",
        "scripts.run_recovery_benchmark",
    ],
)
def test_command_help(module):
    result = execute_module(module, "--help")

    assert_success(result)

    assert "usage:" in result.stdout.lower()


@pytest.fixture
def generated_csv(tmp_path):
    output = tmp_path / "synthetic_transactions.csv"

    result = execute_module(
        "scripts.generate_synthetic_transactions",
        "--count", 1000,
        "--seed", 42,
        "--scenario", "baseline",
        "--batch-id", "standalone-test",
        "--output", output,
    )

    assert_success(result)

    assert output.is_file()

    return output


@pytest.mark.integration
def test_transaction_generator_cli(generated_csv):
    transactions = pd.read_csv(generated_csv)

    assert len(transactions) == 1000
    assert len(transactions.columns) == 11

    assert transactions["payment_id"].is_unique


@pytest.mark.safety
def test_generator_prevents_overwrite(generated_csv):
    original = generated_csv.read_bytes()

    result = execute_module(
        "scripts.generate_synthetic_transactions",
        "--count", 100,
        "--seed", 43,
        "--output", generated_csv,
    )

    assert result.returncode != 0

    assert generated_csv.read_bytes() == original


@pytest.mark.safety
def test_generator_invalid_count(tmp_path):
    output = tmp_path / "invalid.csv"

    result = execute_module(
        "scripts.generate_synthetic_transactions",
        "--count", -1,
        "--output", output,
    )

    assert result.returncode != 0

    assert not output.exists()


@pytest.fixture
def simulated_csv(
    tmp_path,
    generated_csv,
):
    output = tmp_path / "simulated_payments.csv"

    result = execute_module(
        "scripts.run_failure_simulation",
        "--input", generated_csv,
        "--output", output,
        "--seed", 42,
    )

    assert_success(result)

    assert output.is_file()

    return output


@pytest.mark.integration
def test_failure_simulation_cli(simulated_csv):
    payments = pd.read_csv(simulated_csv)

    assert len(payments) == 1000
    assert len(payments.columns) == 17

    assert set(payments["status"]) == {
        "captured",
        "failed",
    }


@pytest.mark.safety
def test_failure_simulator_missing_input(tmp_path):
    output = tmp_path / "output.csv"

    result = execute_module(
        "scripts.run_failure_simulation",
        "--input", tmp_path / "missing.csv",
        "--output", output,
        "--seed", 42,
    )

    assert result.returncode != 0

    assert not output.exists()


@pytest.mark.safety
def test_failure_simulator_prevents_overwrite(
    generated_csv,
    simulated_csv,
):
    original = simulated_csv.read_bytes()

    result = execute_module(
        "scripts.run_failure_simulation",
        "--input", generated_csv,
        "--output", simulated_csv,
        "--seed", 43,
    )

    assert result.returncode != 0

    assert simulated_csv.read_bytes() == original


@pytest.fixture
def benchmark_configuration(
    tmp_path,
    simulation_config,
    cause_probabilities,
    action_parameters,
    rule_preferences,
):
    configuration = {
        "base_config": simulation_config,
        "cause_probabilities": cause_probabilities,
        "action_parameters": action_parameters,
        "rule_preferences": rule_preferences,
    }

    path = tmp_path / "benchmark_config.json"

    path.write_text(
        json.dumps(configuration, indent=2),
        encoding="utf-8",
    )

    return path


@pytest.fixture
def benchmark_output(
    tmp_path,
    benchmark_configuration,
    benchmark_episodes,
):
    input_path = tmp_path / "recovery_episodes.csv"

    benchmark_episodes.to_csv(
        input_path,
        index=False,
    )

    output = tmp_path / "benchmark_results"

    result = execute_module(
        "scripts.run_recovery_benchmark",
        "--input", input_path,
        "--config", benchmark_configuration,
        "--scenario", "baseline",
        "--seeds", 42, 43,
        "--warmup-fraction", 0.70,
        "--limit", 20,
        "--output-dir", output,
    )

    assert_success(result)

    assert output.is_dir()

    return output


@pytest.mark.integration
def test_benchmark_output_files(benchmark_output):
    expected_files = {
        "benchmark_records.csv",
        "seed_metrics.csv",
        "strategy_summary.csv",
        "benchmark_metadata.json",
    }

    actual_files = {
        path.name
        for path in benchmark_output.iterdir()
        if path.is_file()
    }

    assert actual_files == expected_files


@pytest.mark.integration
def test_benchmark_records(benchmark_output):
    records = pd.read_csv(
        benchmark_output / "benchmark_records.csv"
    )

    assert len(records) == 160

    assert records["strategy"].nunique() == 4


@pytest.mark.integration
def test_benchmark_strategy_summary(benchmark_output):
    summary = pd.read_csv(
        benchmark_output / "strategy_summary.csv"
    )

    assert len(summary) == 4

    assert summary["safety_violations"].sum() == 0


@pytest.mark.safety
def test_benchmark_metadata(benchmark_output):
    metadata = json.loads(
        (
            benchmark_output
            / "benchmark_metadata.json"
        ).read_text(encoding="utf-8")
    )

    assert metadata["simulation_only"] is True
    assert metadata["execution_authorized"] is False

    assert (
        metadata["automatic_payment_retry_allowed"]
        is False
    )


@pytest.mark.safety
def test_benchmark_prevents_overwrite(
    tmp_path,
    benchmark_configuration,
    benchmark_episodes,
    benchmark_output,
):
    input_path = tmp_path / "overwrite_input.csv"

    benchmark_episodes.to_csv(
        input_path,
        index=False,
    )

    original = {
        path.name: path.read_bytes()
        for path in benchmark_output.iterdir()
        if path.is_file()
    }

    result = execute_module(
        "scripts.run_recovery_benchmark",
        "--input", input_path,
        "--config", benchmark_configuration,
        "--seeds", 42,
        "--limit", 20,
        "--output-dir", benchmark_output,
    )

    assert result.returncode != 0

    current = {
        path.name: path.read_bytes()
        for path in benchmark_output.iterdir()
        if path.is_file()
    }

    assert current == original
