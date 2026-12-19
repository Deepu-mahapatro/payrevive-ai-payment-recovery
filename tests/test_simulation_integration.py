
"""Verify synthetic payments and recovery simulation."""

from copy import deepcopy

import pandas as pd
import pytest

from app.core.constants import FAILURE_CAUSES

from app.simulation.transaction_generator import (
    generate_transactions,
    validate_transactions,
    TRANSACTION_COLUMNS,
)

from app.simulation.failure_simulator import (
    simulate_payment_failures,
    validate_complete_transactions,
    COMPLETE_TRANSACTION_COLUMNS,
)

from app.simulation.outcome_simulator import (
    simulate_recovery_outcome,
    validate_simulated_outcome,
)

from app.simulation.benchmark import run_benchmark

from app.simulation.baseline_strategies import (
    BENCHMARK_STRATEGIES,
)


@pytest.fixture(scope="module")
def synthetic_transactions():
    return generate_transactions(
        count=1000,
        seed=42,
        scenario="baseline",
        batch_id="integration-test",
    )


@pytest.fixture(scope="module")
def simulated_payments(synthetic_transactions):
    return simulate_payment_failures(
        synthetic_transactions,
        seed=42,
    )


@pytest.mark.integration
def test_transaction_generation(synthetic_transactions):
    assert len(synthetic_transactions) == 1000

    assert tuple(
        synthetic_transactions.columns
    ) == tuple(TRANSACTION_COLUMNS)

    validate_transactions(synthetic_transactions)


@pytest.mark.integration
def test_unique_payment_identifiers(
    synthetic_transactions,
):
    assert synthetic_transactions["payment_id"].is_unique
    assert synthetic_transactions["order_id"].is_unique


@pytest.mark.integration
def test_transaction_amounts(synthetic_transactions):
    assert synthetic_transactions["amount"].gt(0).all()

    assert set(
        synthetic_transactions["currency"]
    ) == {"INR"}


@pytest.mark.integration
def test_transaction_reproducibility(
    synthetic_transactions,
):
    repeated = generate_transactions(
        count=1000,
        seed=42,
        scenario="baseline",
        batch_id="integration-test",
    )

    pd.testing.assert_frame_equal(
        synthetic_transactions,
        repeated,
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    "scenario",
    ["baseline", "maintenance", "bank_outage"],
)
def test_transaction_scenarios(scenario):
    transactions = generate_transactions(
        count=100,
        seed=42,
        scenario=scenario,
        batch_id=f"scenario-{scenario}",
    )

    assert len(transactions) == 100
    assert set(transactions["scenario"]) == {scenario}

    validate_transactions(transactions)


@pytest.mark.integration
def test_failure_simulation_schema(simulated_payments):
    assert len(simulated_payments) == 1000

    assert tuple(
        simulated_payments.columns
    ) == tuple(COMPLETE_TRANSACTION_COLUMNS)

    validate_complete_transactions(simulated_payments)


@pytest.mark.integration
def test_payment_status_distribution(simulated_payments):
    statuses = set(simulated_payments["status"])

    assert statuses == {"captured", "failed"}


@pytest.mark.integration
def test_failure_cause_distribution(simulated_payments):
    failed = simulated_payments[
        simulated_payments["status"] == "failed"
    ]

    assert not failed.empty

    assert set(failed["true_cause"]).issubset(
        FAILURE_CAUSES
    )

    assert failed["true_cause"].notna().all()


@pytest.mark.integration
def test_captured_payment_error_fields(simulated_payments):
    captured = simulated_payments[
        simulated_payments["status"] == "captured"
    ]

    error_fields = [
        "error_code",
        "error_source",
        "error_step",
        "error_reason",
        "true_cause",
    ]

    assert captured[error_fields].isna().all().all()


@pytest.mark.integration
def test_failed_payment_error_fields(simulated_payments):
    failed = simulated_payments[
        simulated_payments["status"] == "failed"
    ]

    error_fields = [
        "error_code",
        "error_source",
        "error_step",
        "error_reason",
        "true_cause",
    ]

    assert failed[error_fields].notna().all().all()


@pytest.mark.integration
def test_failure_simulation_reproducibility(
    synthetic_transactions,
    simulated_payments,
):
    repeated = simulate_payment_failures(
        synthetic_transactions,
        seed=42,
    )

    pd.testing.assert_frame_equal(
        simulated_payments,
        repeated,
    )


@pytest.mark.integration
def test_simulation_input_integrity(
    synthetic_transactions,
):
    original = synthetic_transactions.copy(deep=True)

    simulate_payment_failures(
        synthetic_transactions,
        seed=43,
    )

    pd.testing.assert_frame_equal(
        synthetic_transactions,
        original,
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    "action",
    [
        "IMMEDIATE_RETRY",
        "DELAYED_RETRY",
        "NOTIFY_CUSTOMER",
        "MANUAL_REVIEW",
        "NO_ACTION",
    ],
)
def test_recovery_outcome(
    payment_context,
    scenario_manager,
    action,
):
    arguments = scenario_manager.get_outcome_arguments(
        "baseline"
    )

    outcome = simulate_recovery_outcome(
        context=payment_context,
        action=action,
        seed=42,
        episode_id="OUTCOME-001",
        **arguments,
    )

    assert outcome["recovery_success"] in (0, 1)

    assert outcome["reward"] == outcome["recovery_success"]

    assert outcome["recovery_cost"] >= 0
    assert outcome["recovery_time_minutes"] >= 0

    assert 0 <= outcome["simulated_probability"] <= 1

    assert (
        outcome["outcome_source"]
        == "SYNTHETIC_SIMULATION"
    )

    validate_simulated_outcome(
        outcome,
        payment_context["amount"],
        arguments["config"][
            "observation_horizon_minutes"
        ],
    )


@pytest.mark.integration
def test_outcome_reproducibility(
    payment_context,
    scenario_manager,
):
    arguments = scenario_manager.get_outcome_arguments(
        "baseline"
    )

    first = simulate_recovery_outcome(
        payment_context,
        "NOTIFY_CUSTOMER",
        42,
        "OUTCOME-002",
        **arguments,
    )

    second = simulate_recovery_outcome(
        payment_context,
        "NOTIFY_CUSTOMER",
        42,
        "OUTCOME-002",
        **arguments,
    )

    assert first == second


@pytest.fixture
def benchmark_result(
    benchmark_episodes,
    scenario_manager,
    rule_preferences,
):
    return run_benchmark(
        episodes=benchmark_episodes,
        scenario_manager=scenario_manager,
        rule_preferences=rule_preferences,
        scenario="baseline",
        seeds=(42, 43),
        warmup_fraction=0.70,
    )


@pytest.mark.integration
def test_benchmark_strategies(benchmark_result):
    records = benchmark_result["records"]

    assert set(records["strategy"]) == set(
        BENCHMARK_STRATEGIES
    )

    assert len(records) == 160


@pytest.mark.integration
def test_benchmark_summary(benchmark_result):
    summary = benchmark_result["summary"]

    assert len(summary) == 4

    assert set(summary["strategy"]) == set(
        BENCHMARK_STRATEGIES
    )

    assert summary["recovery_rate"].between(0, 1).all()


@pytest.mark.safety
def test_benchmark_execution_restrictions(
    benchmark_result,
):
    assert benchmark_result["simulation_only"] is True

    assert benchmark_result["execution_authorized"] is False

    assert (
        benchmark_result["automatic_payment_retry_allowed"]
        is False
    )

    assert (
        benchmark_result["summary"]["safety_violations"].sum()
        == 0
    )


@pytest.mark.integration
def test_benchmark_state_isolation(benchmark_result):
    states = benchmark_result["policy_states"]

    assert len(states) == 8

    assert len({
        id(state)
        for state in states.values()
    }) == 8


@pytest.mark.integration
def test_benchmark_reproducibility(
    benchmark_episodes,
    scenario_manager,
    rule_preferences,
):
    arguments = {
        "episodes": benchmark_episodes,
        "scenario_manager": scenario_manager,
        "rule_preferences": rule_preferences,
        "scenario": "baseline",
        "seeds": (42,),
        "warmup_fraction": 0.70,
    }

    first = run_benchmark(**arguments)
    second = run_benchmark(**arguments)

    pd.testing.assert_frame_equal(
        first["records"],
        second["records"],
    )

    pd.testing.assert_frame_equal(
        first["summary"],
        second["summary"],
    )

    assert first["policy_states"] == second["policy_states"]


@pytest.mark.integration
def test_benchmark_input_integrity(
    benchmark_episodes,
    scenario_manager,
    rule_preferences,
):
    original_episodes = benchmark_episodes.copy(deep=True)
    original_preferences = deepcopy(rule_preferences)

    run_benchmark(
        episodes=benchmark_episodes,
        scenario_manager=scenario_manager,
        rule_preferences=rule_preferences,
        seeds=(42,),
    )

    pd.testing.assert_frame_equal(
        benchmark_episodes,
        original_episodes,
    )

    assert rule_preferences == original_preferences
