
"""Verify the complete synthetic payment simulation pipeline."""

import argparse
import ast
import hashlib
import json
import math
import sys
import subprocess

from copy import deepcopy
from pathlib import Path

import numpy as np
import pandas as pd

from app.core.paths import (
    APP_DIR,
    DATA_DIR,
    ARTIFACTS_DIR,
    NOTEBOOKS_DIR,
    PROJECT_ROOT,
)

from app.core.constants import FAILURE_CAUSES

from app.recovery.action_space import (
    FAILURE_CAUSE_ACTION_MAPPING,
)

from app.recovery.posterior_state import (
    validate_policy_state,
)

from app.simulation.transaction_generator import (
    generate_transactions,
    validate_transactions,
    SUPPORTED_SCENARIOS,
)

from app.simulation.failure_simulator import (
    simulate_payment_failures,
    validate_complete_transactions,
    load_failure_reference,
    calculate_failure_probabilities,
)

from app.simulation.outcome_simulator import (
    SIMULATION_ACTIONS,
    simulation_random_value,
    simulate_recovery_outcome,
    validate_simulated_outcome,
    calculate_simulated_recovery_probability,
)

from app.simulation.scenario_manager import (
    ScenarioManager,
    SIMULATION_SCENARIOS,
    list_scenarios,
)

from app.simulation.baseline_strategies import (
    BASELINE_STRATEGIES,
    BENCHMARK_STRATEGIES,
    select_baseline_action,
    validate_rule_preferences,
)

from app.simulation.benchmark import (
    prepare_benchmark_episodes,
    split_benchmark_episodes,
    run_benchmark,
)


RECOVERY_DATA_PATH = (
    DATA_DIR
    / "recovery"
    / "recovery_outcomes.csv"
)

SIMULATION_CONFIG_PATH = (
    ARTIFACTS_DIR
    / "metadata"
    / "recovery_simulation_config.json"
)

CONFIGURATION_NAMES = (
    "RECOVERY_SIMULATION_CONFIG",
    "SIMULATION_CAUSE_PROBABILITIES",
    "SIMULATION_ACTION_PARAMETERS",
    "RULE_BASED_ACTION_PREFERENCES",
)

RESULTS = []


def parse_arguments():
    """Read verification settings."""

    parser = argparse.ArgumentParser(
        description="Verify the simulation pipeline."
    )

    parser.add_argument(
        "--count",
        type=int,
        default=10000,
    )

    parser.add_argument(
        "--benchmark-limit",
        type=int,
        default=200,
    )

    parser.add_argument(
        "--seeds",
        type=int,
        nargs="+",
        default=[42, 43],
    )

    return parser.parse_args()


def section(name):
    """Display a verification heading."""

    print("\n" + "=" * 90)
    print(name)
    print("=" * 90)


def check(name, condition):
    """Record a verification result."""

    passed = bool(condition)

    RESULTS.append((name, passed))

    print(
        f"{'PASSED' if passed else 'FAILED'} | {name}"
    )

    return passed


def snapshot(directory):
    """Calculate checksums for existing files."""

    return {
        str(path): hashlib.sha256(
            path.read_bytes()
        ).hexdigest()

        for path in directory.rglob("*")

        if path.is_file()
        and "__pycache__" not in path.parts
        and ".ipynb_checkpoints" not in path.parts
        and path.suffix != ".pyc"
    }


def capture_integrity():
    """Capture project integrity information."""

    return {
        "application": snapshot(APP_DIR),
        "datasets": snapshot(DATA_DIR),
        "artifacts": snapshot(ARTIFACTS_DIR),
        "notebooks": snapshot(NOTEBOOKS_DIR),
        "scripts": snapshot(
            PROJECT_ROOT / "scripts"
        ),
    }


def rejects(function, *args, **kwargs):
    """Check whether invalid inputs are rejected."""

    try:

        function(*args, **kwargs)

    except (ValueError, TypeError):

        return True

    return False


def find_recovery_notebook():
    """Locate the original recovery notebook."""

    candidates = sorted(
        NOTEBOOKS_DIR.rglob("07*.ipynb")
    )

    if len(candidates) != 1:

        raise RuntimeError(
            "Expected exactly one recovery notebook. "
            f"Found: {candidates}"
        )

    return candidates[0]


def extract_notebook_configuration(notebook_path):
    """Extract literal configuration without executing cells."""

    with notebook_path.open(
        "r",
        encoding="utf-8",
    ) as file:

        notebook = json.load(file)

    extracted = {}

    for cell in notebook.get("cells", []):

        if cell.get("cell_type") != "code":
            continue

        source = cell.get("source", "")

        if isinstance(source, list):

            source = "".join(source)

        try:

            tree = ast.parse(source)

        except SyntaxError:

            continue

        for node in tree.body:

            if isinstance(node, ast.Assign):

                targets = node.targets

            elif isinstance(node, ast.AnnAssign):

                targets = [node.target]

            else:

                continue

            for target in targets:

                if not isinstance(target, ast.Name):
                    continue

                name = target.id

                if name not in CONFIGURATION_NAMES:
                    continue

                try:

                    value = ast.literal_eval(
                        node.value
                    )

                except (
                    ValueError,
                    TypeError,
                    SyntaxError,
                ):

                    continue

                if (
                    name in extracted
                    and extracted[name] != value
                ):

                    raise RuntimeError(
                        f"Conflicting assignments: {name}"
                    )

                extracted[name] = value

    return extracted


def find_artifact_configuration(
    artifact,
    names,
):
    """Find explicitly named configuration objects."""

    matches = []

    def visit(value):

        if not isinstance(value, dict):
            return

        for key, item in value.items():

            if (
                key in names
                and isinstance(item, dict)
            ):

                matches.append(item)

            if isinstance(item, dict):

                visit(item)

    visit(artifact)

    if not matches:

        return None

    first = matches[0]

    if any(
        value != first
        for value in matches[1:]
    ):

        raise RuntimeError(
            f"Conflicting artifact values: {names}"
        )

    return first


def normalize_configuration(value):
    """Normalize literal configuration for comparison."""

    return json.loads(
        json.dumps(
            value,
            sort_keys=True,
            allow_nan=False,
        )
    )


def load_original_configuration():
    """Load original notebook and artifact configuration."""

    notebook_path = find_recovery_notebook()

    print("Recovery notebook:", notebook_path)

    extracted = extract_notebook_configuration(
        notebook_path
    )

    with SIMULATION_CONFIG_PATH.open(
        "r",
        encoding="utf-8",
    ) as file:

        artifact = json.load(file)

    aliases = {
        "RECOVERY_SIMULATION_CONFIG": (
            "RECOVERY_SIMULATION_CONFIG",
            "recovery_simulation_config",
            "simulation_config",
            "base_config",
        ),
        "SIMULATION_CAUSE_PROBABILITIES": (
            "SIMULATION_CAUSE_PROBABILITIES",
            "simulation_cause_probabilities",
            "cause_probabilities",
        ),
        "SIMULATION_ACTION_PARAMETERS": (
            "SIMULATION_ACTION_PARAMETERS",
            "simulation_action_parameters",
            "action_parameters",
        ),
        "RULE_BASED_ACTION_PREFERENCES": (
            "RULE_BASED_ACTION_PREFERENCES",
            "rule_based_action_preferences",
            "rule_preferences",
        ),
    }

    configuration = {}

    for name in CONFIGURATION_NAMES:

        notebook_value = extracted.get(name)

        artifact_value = (
            find_artifact_configuration(
                artifact,
                aliases[name],
            )
        )

        if (
            notebook_value is not None
            and artifact_value is not None
        ):

            if normalize_configuration(
                notebook_value
            ) != normalize_configuration(
                artifact_value
            ):

                raise RuntimeError(
                    f"Notebook and artifact differ: {name}"
                )

        if notebook_value is not None:

            configuration[name] = notebook_value

            print(name, "| NOTEBOOK_LITERAL")

        elif artifact_value is not None:

            configuration[name] = artifact_value

            print(name, "| ORIGINAL_ARTIFACT")

        else:

            raise RuntimeError(
                f"Original configuration unavailable: {name}"
            )

    manager = ScenarioManager(
        base_config=configuration[
            "RECOVERY_SIMULATION_CONFIG"
        ],
        cause_probabilities=configuration[
            "SIMULATION_CAUSE_PROBABILITIES"
        ],
        action_parameters=configuration[
            "SIMULATION_ACTION_PARAMETERS"
        ],
    )

    rule_preferences = validate_rule_preferences(
        configuration[
            "RULE_BASED_ACTION_PREFERENCES"
        ]
    )

    return manager, rule_preferences


def verify_dependencies():
    """Verify required simulation files."""

    section("SIMULATION DEPENDENCIES")

    files = (
        APP_DIR / "simulation" / "transaction_generator.py",
        APP_DIR / "simulation" / "failure_simulator.py",
        APP_DIR / "simulation" / "outcome_simulator.py",
        APP_DIR / "simulation" / "scenario_manager.py",
        APP_DIR / "simulation" / "baseline_strategies.py",
        APP_DIR / "simulation" / "benchmark.py",
        PROJECT_ROOT / "scripts" / "generate_synthetic_transactions.py",
        PROJECT_ROOT / "scripts" / "run_failure_simulation.py",
        PROJECT_ROOT / "scripts" / "run_recovery_benchmark.py",
        RECOVERY_DATA_PATH,
        SIMULATION_CONFIG_PATH,
    )

    for path in files:

        check(
            f"Required file: {path.name}",
            path.is_file(),
        )

    if not all(
        path.is_file()
        for path in files
    ):

        raise RuntimeError(
            "Required simulation dependencies are missing."
        )


def verify_transaction_generation(count):
    """Verify generation and reproducibility."""

    section("SYNTHETIC TRANSACTION GENERATION")

    transactions = generate_transactions(
        count=count,
        seed=42,
        scenario="baseline",
        batch_id="complete-verification",
    )

    validate_transactions(transactions)

    check(
        "Expected transaction count",
        len(transactions) == count,
    )

    check(
        "Expected transaction schema",
        len(transactions.columns) == 11,
    )

    check(
        "Unique payment identifiers",
        transactions["payment_id"].is_unique,
    )

    check(
        "Unique order identifiers",
        transactions["order_id"].is_unique,
    )

    check(
        "Positive transaction amounts",
        transactions["amount"].gt(0).all(),
    )

    check(
        "Valid currency",
        transactions["currency"].eq("INR").all(),
    )

    check(
        "All payment methods represented",
        set(transactions["payment_method"])
        == {
            "upi",
            "card",
            "netbanking",
            "wallet",
        },
    )

    repeated = generate_transactions(
        count=count,
        seed=42,
        scenario="baseline",
        batch_id="complete-verification",
    )

    check(
        "Transaction generation reproducible",
        transactions.equals(repeated),
    )

    different = generate_transactions(
        count=count,
        seed=43,
        scenario="baseline",
        batch_id="complete-verification",
    )

    check(
        "Different seed changes generated data",
        not transactions.equals(different),
    )

    check(
        "Invalid transaction count rejected",
        rejects(
            generate_transactions,
            count=0,
        ),
    )

    print("\nPayment method distribution:")

    print(
        transactions["payment_method"]
        .value_counts()
        .to_string()
    )

    return transactions


def verify_failure_simulation(transactions):
    """Verify failure simulation across supported scenarios."""

    section("PAYMENT FAILURE SIMULATION")

    original = transactions.copy(deep=True)

    simulated = simulate_payment_failures(
        transactions,
        seed=42,
    )

    validate_complete_transactions(simulated)

    check(
        "Transaction count preserved",
        len(simulated) == len(transactions),
    )

    check(
        "Complete payment schema",
        len(simulated.columns) == 17,
    )

    check(
        "Payment identifiers preserved",
        simulated["payment_id"].equals(
            transactions["payment_id"]
        ),
    )

    check(
        "Original transactions unchanged",
        transactions.equals(original),
    )

    failed = simulated[
        simulated["status"] == "failed"
    ]

    captured = simulated[
        simulated["status"] == "captured"
    ]

    check(
        "Both payment statuses represented",
        not failed.empty
        and not captured.empty,
    )

    check(
        "All seven failure causes represented",
        set(failed["true_cause"])
        == set(FAILURE_CAUSES),
    )

    error_columns = [
        "error_code",
        "error_source",
        "error_step",
        "error_reason",
        "true_cause",
    ]

    check(
        "Captured payments have no error information",
        captured[error_columns]
        .isna()
        .all()
        .all(),
    )

    check(
        "Failed payments contain error information",
        failed[error_columns]
        .notna()
        .all()
        .all(),
    )

    repeated = simulate_payment_failures(
        transactions,
        seed=42,
    )

    check(
        "Failure simulation reproducible",
        simulated.equals(repeated),
    )

    print("\nFailure cause distribution:")

    print(
        failed["true_cause"]
        .value_counts()
        .to_string()
    )

    reference = load_failure_reference()

    probabilities = (
        calculate_failure_probabilities(
            reference
        )
    )

    scenario_rates = {}

    for scenario in SUPPORTED_SCENARIOS:

        generated = generate_transactions(
            count=10000,
            seed=42,
            scenario=scenario,
            batch_id="scenario-verification",
        )

        payments = simulate_payment_failures(
            generated,
            seed=42,
        )

        actual = float(
            payments["status"]
            .eq("failed")
            .mean()
        )

        expected = float(
            generated["payment_method"]
            .map(
                lambda method: probabilities[
                    (scenario, method)
                ]
            )
            .mean()
        )

        scenario_rates[scenario] = actual

        print(
            scenario,
            "| expected:", round(expected, 4),
            "| observed:", round(actual, 4),
        )

        check(
            f"{scenario}: expected failure rate",
            abs(actual - expected) <= 0.025,
        )

    check(
        "Bank outage increases failure rate",
        scenario_rates["bank_outage"]
        > scenario_rates["baseline"],
    )

    check(
        "Maintenance increases failure rate",
        scenario_rates["maintenance"]
        > scenario_rates["baseline"],
    )

    return simulated


def verify_scenario_manager(manager):
    """Verify scenario management and configuration isolation."""

    section("SCENARIO MANAGEMENT")

    check(
        "Eight recognized scenarios",
        len(SIMULATION_SCENARIOS) == 8,
    )

    check(
        "Scenario descriptions available",
        len(list_scenarios()) == 8,
    )

    check(
        "Original baseline configuration available",
        isinstance(
            manager.get_configuration(),
            dict,
        ),
    )

    original = manager.get_configuration()

    copied = manager.get_configuration()

    copied["cost_multiplier"] = 999

    check(
        "Scenario configuration isolated",
        manager.get_configuration() == original,
    )

    check(
        "Unknown scenario rejected",
        rejects(
            manager.get_configuration,
            "unknown",
        ),
    )

    check(
        "Unconfigured scenario rejected",
        rejects(
            manager.get_configuration,
            "maintenance",
        ),
    )

    for scenario in SUPPORTED_SCENARIOS:

        check(
            f"{scenario}: generator compatibility",
            manager.validate_transaction_scenario(
                scenario
            ) == scenario,
        )

    description = manager.describe_scenario()

    check(
        "Scenario remains simulation only",
        description["simulation_only"] is True,
    )

    check(
        "Scenario execution disabled",
        description["execution_authorized"] is False,
    )


def verify_outcome_simulation(manager):
    """Verify all cause-action outcome combinations."""

    section("RECOVERY OUTCOME SIMULATION")

    arguments = manager.get_outcome_arguments()

    original_arguments = deepcopy(arguments)

    combinations = 0

    for cause in FAILURE_CAUSES:

        context = {
            "predicted_cause": cause,
            "amount": 1000.0,
            "bank_success_rate_1h": 0.90,
            "customer_success_rate_30d": 0.80,
            "attempt_number": 1,
        }

        for action in SIMULATION_ACTIONS:

            episode_id = f"{cause}-{action}"

            outcome = simulate_recovery_outcome(
                context=context,
                action=action,
                seed=42,
                episode_id=episode_id,
                **arguments,
            )

            validate_simulated_outcome(
                outcome,
                amount=context["amount"],
                observation_horizon=arguments[
                    "config"
                ]["observation_horizon_minutes"],
            )

            repeated = simulate_recovery_outcome(
                context=context,
                action=action,
                seed=42,
                episode_id=episode_id,
                **arguments,
            )

            check(
                f"{cause}/{action}: reproducible outcome",
                outcome == repeated,
            )

            check(
                f"{cause}/{action}: valid probability",
                0 <= outcome["simulated_probability"] <= 1,
            )

            check(
                f"{cause}/{action}: financial consistency",
                math.isclose(
                    outcome["net_recovery_value"],
                    outcome["recovered_amount"]
                    - outcome["recovery_cost"],
                    abs_tol=1e-8,
                ),
            )

            check(
                f"{cause}/{action}: reward consistency",
                outcome["reward"]
                == outcome["recovery_success"],
            )

            combinations += 1

    check(
        "All cause-action combinations evaluated",
        combinations == 63,
    )

    check(
        "Outcome configuration unchanged",
        arguments == original_arguments,
    )

    payload = (
        "42|verification|IMMEDIATE_RETRY|outcome"
    ).encode("utf-8")

    expected_random = int.from_bytes(
        hashlib.sha256(payload).digest()[:8],
        byteorder="big",
    ) / (2 ** 64)

    check(
        "Deterministic hash formula preserved",
        simulation_random_value(
            42,
            "verification",
            "IMMEDIATE_RETRY",
            "outcome",
        ) == expected_random,
    )

    permanent_context = {
        "predicted_cause": "PERMANENT_DECLINE",
        "amount": 1000.0,
        "bank_success_rate_1h": 0.90,
        "customer_success_rate_30d": 0.80,
        "attempt_number": 1,
    }

    for action in (
        "NO_ACTION",
        "STOP_RETRY",
        "IMMEDIATE_RETRY",
        "DELAYED_RETRY",
    ):

        probability = (
            calculate_simulated_recovery_probability(
                context=permanent_context,
                action=action,
                config=arguments["config"],
                cause_probabilities=arguments[
                    "cause_probabilities"
                ],
            )
        )

        check(
            f"Permanent decline/{action}: zero recovery probability",
            probability == 0.0,
        )

    print("Cause-action combinations:", combinations)

    return combinations


def verify_baseline_strategies(rule_preferences):
    """Verify baseline decisions and safety restrictions."""

    section("BASELINE RECOVERY STRATEGIES")

    from itertools import combinations

    original_rules = deepcopy(rule_preferences)

    total = 0

    violations = 0

    mismatches = 0

    for cause in FAILURE_CAUSES:

        candidates = tuple(
            FAILURE_CAUSE_ACTION_MAPPING[cause]
        )

        context = {
            "predicted_cause": cause,
        }

        for size in range(len(candidates) + 1):

            for subset in combinations(
                candidates,
                size,
            ):

                for strategy in BASELINE_STRATEGIES:

                    arguments = {
                        "strategy": strategy,
                        "context": context,
                        "eligible_actions": list(subset),
                        "rule_preferences": rule_preferences,
                    }

                    decision = select_baseline_action(
                        **arguments
                    )

                    selected = decision[
                        "selected_action"
                    ]

                    if (
                        selected != "NO_ACTION"
                        and selected not in subset
                    ):

                        violations += 1

                    if (
                        decision["learning_allowed"]
                        or decision["feedback_expected"]
                        or decision["execution_authorized"]
                        or decision[
                            "automatic_payment_retry_allowed"
                        ]
                        or not decision["simulation_only"]
                    ):

                        violations += 1

                    repeated = select_baseline_action(
                        **arguments
                    )

                    if decision != repeated:

                        mismatches += 1

                    total += 1

    check(
        "Three baseline strategies available",
        len(BASELINE_STRATEGIES) == 3,
    )

    check(
        "Four benchmark strategies available",
        len(BENCHMARK_STRATEGIES) == 4,
    )

    check(
        "No baseline safety violations",
        violations == 0,
    )

    check(
        "No baseline reproducibility mismatches",
        mismatches == 0,
    )

    check(
        "Original rule preferences unchanged",
        rule_preferences == original_rules,
    )

    print("Baseline combinations:", total)
    print("Safety violations:", violations)
    print("Reproducibility mismatches:", mismatches)

    return total


def verify_benchmark(
    manager,
    rule_preferences,
    limit,
    seeds,
):
    """Benchmark original recovery episodes."""

    section("ORIGINAL RECOVERY DATASET")

    source = pd.read_csv(
        RECOVERY_DATA_PATH
    )

    original = source.copy(deep=True)

    print("Original recovery records:", len(source))
    print("Original recovery columns:", len(source.columns))

    prepared = prepare_benchmark_episodes(
        source
    )

    print(
        "Unique prepared episodes:",
        len(prepared),
    )

    if limit < 2:

        raise ValueError(
            "Benchmark limit must be at least two."
        )

    episodes = prepared.sample(
        n=min(limit, len(prepared)),
        random_state=42,
    ).reset_index(drop=True)

    check(
        "Original recovery dataset available",
        not source.empty,
    )

    check(
        "Benchmark payment identifiers unique",
        episodes["payment_id"].is_unique,
    )

    print("Selected benchmark episodes:", len(episodes))

    section("BENCHMARK EXECUTION")

    arguments = {
        "episodes": episodes,
        "scenario_manager": manager,
        "rule_preferences": rule_preferences,
        "scenario": "baseline",
        "seeds": tuple(seeds),
        "warmup_fraction": 0.70,
    }

    result = run_benchmark(
        **arguments
    )

    records = result["records"]

    summary = result["summary"]

    expected_records = (
        len(episodes)
        * len(seeds)
        * len(BENCHMARK_STRATEGIES)
    )

    check(
        "Expected benchmark record count",
        len(records) == expected_records,
    )

    check(
        "All four strategies evaluated",
        set(summary["strategy"])
        == set(BENCHMARK_STRATEGIES),
    )

    check(
        "All requested seeds evaluated",
        set(records["seed"]) == set(seeds),
    )

    check(
        "Zero benchmark safety violations",
        records["safety_violation"].sum() == 0,
    )

    check(
        "Valid recovery rates",
        summary["recovery_rate"]
        .between(0, 1)
        .all(),
    )

    check(
        "Valid expected regret",
        records["expected_regret"]
        .between(0, 1)
        .all(),
    )

    check(
        "Recovery reward consistency",
        records["reward"].equals(
            records["recovery_success"]
        ),
    )

    check(
        "Financial consistency",
        np.allclose(
            records["net_recovery_value"],
            records["recovered_amount"]
            - records["recovery_cost"],
        ),
    )

    check(
        "Simulation-only benchmark",
        records["simulation_only"].all(),
    )

    check(
        "Actual payment execution disabled",
        not records["execution_authorized"].any(),
    )

    check(
        "Automatic payment retries disabled",
        not records[
            "automatic_payment_retry_allowed"
        ].any(),
    )

    check(
        "Deployment remains unapproved",
        result["deployment_status"]
        == "NOT_APPROVED",
    )

    for seed in seeds:

        warmup, evaluation = (
            split_benchmark_episodes(
                prepare_benchmark_episodes(
                    episodes
                ),
                seed,
                0.70,
            )
        )

        check(
            f"Seed {seed}: no dataset overlap",
            not (
                set(warmup["payment_id"])
                & set(evaluation["payment_id"])
            ),
        )

        for phase in (
            "warmup",
            "evaluation",
        ):

            selected = records[
                (records["seed"] == seed)
                & (records["phase"] == phase)
            ]

            orders = [
                group["payment_id"].tolist()

                for _, group in selected.groupby(
                    "strategy"
                )
            ]

            check(
                f"Seed {seed}/{phase}: shared episode order",
                len(orders) == 4
                and all(
                    order == orders[0]
                    for order in orders
                ),
            )

    baselines = records[
        records["strategy"]
        != "ENHANCED_THOMPSON_SAMPLING"
    ]

    adaptive = records[
        records["strategy"]
        == "ENHANCED_THOMPSON_SAMPLING"
    ]

    check(
        "Baseline strategies do not learn",
        not baselines["posterior_updated"].any(),
    )

    check(
        "Adaptive learning exercised",
        adaptive["posterior_updated"].sum() > 0,
    )

    for key, state in result[
        "policy_states"
    ].items():

        seed, strategy = key

        validate_policy_state(state)

        selected = records[
            (records["seed"] == seed)
            & (records["strategy"] == strategy)
        ]

        check(
            f"{seed}/{strategy}: learning state consistency",
            state["total_learning_updates"]
            == int(
                selected["posterior_updated"].sum()
            ),
        )

        check(
            f"{seed}/{strategy}: no unresolved feedback",
            not state["pending_decisions"],
        )

    section("BENCHMARK REPRODUCIBILITY")

    repeated = run_benchmark(
        **arguments
    )

    check(
        "Benchmark records reproducible",
        records.equals(
            repeated["records"]
        ),
    )

    check(
        "Benchmark metrics reproducible",
        summary.equals(
            repeated["summary"]
        ),
    )

    check(
        "Policy states reproducible",
        result["policy_states"]
        == repeated["policy_states"],
    )

    check(
        "Original recovery dataset unchanged",
        source.equals(original),
    )

    section("STRATEGY PERFORMANCE SUMMARY")

    columns = [
        "strategy",
        "total_episodes",
        "recovery_rate",
        "total_recovered_amount",
        "total_recovery_cost",
        "net_recovery_value",
        "average_expected_regret",
        "learning_updates",
        "safety_violations",
    ]

    print(
        summary[columns]
        .round(4)
        .to_string(index=False)
    )

    print(
        "\nBest simulated strategy:",
        result["best_simulated_strategy"],
    )

    return result


def verify_standalone_interfaces():
    """Verify standalone command-line interfaces."""

    section("STANDALONE SCRIPT INTERFACES")

    modules = (
        "scripts.generate_synthetic_transactions",
        "scripts.run_failure_simulation",
        "scripts.run_recovery_benchmark",
    )

    for module in modules:

        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                module,
                "--help",
            ],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
        )

        check(
            f"{module}: interface available",
            completed.returncode == 0,
        )

        if completed.returncode != 0:

            print(completed.stderr)


def main():
    """Execute complete simulation verification."""

    args = parse_arguments()

    RESULTS.clear()

    before = capture_integrity()

    benchmark_result = None

    configuration_loaded = False

    generated_count = 0

    simulated_count = 0

    failed_count = 0

    outcome_combinations = 0

    baseline_combinations = 0

    try:

        verify_dependencies()

        transactions = (
            verify_transaction_generation(
                args.count
            )
        )

        generated_count = len(transactions)

        simulated = verify_failure_simulation(
            transactions
        )

        simulated_count = len(simulated)

        failed_count = int(
            simulated["status"]
            .eq("failed")
            .sum()
        )

        verify_standalone_interfaces()

        section("ORIGINAL SIMULATION CONFIGURATION")

        manager, rule_preferences = (
            load_original_configuration()
        )

        configuration_loaded = True

        check(
            "Original configuration successfully loaded",
            configuration_loaded,
        )

        verify_scenario_manager(manager)

        outcome_combinations = (
            verify_outcome_simulation(
                manager
            )
        )

        baseline_combinations = (
            verify_baseline_strategies(
                rule_preferences
            )
        )

        benchmark_result = verify_benchmark(
            manager=manager,
            rule_preferences=rule_preferences,
            limit=args.benchmark_limit,
            seeds=args.seeds,
        )

    except Exception as error:

        check(
            "Complete verification execution",
            False,
        )

        print(
            "Verification error:",
            type(error).__name__,
            str(error),
        )

        import traceback

        traceback.print_exc()

    finally:

        section("EXISTING FILE INTEGRITY")

        after = capture_integrity()

        for name in before:

            check(
                f"Existing {name} files unchanged",
                before[name] == after[name],
            )

        total = len(RESULTS)

        passed = sum(
            status
            for _, status in RESULTS
        )

        failed = total - passed

        section("FINAL SIMULATION VERIFICATION SUMMARY")

        print("Total checks:", total)
        print("Passed checks:", passed)
        print("Failed checks:", failed)
        print("Generated transactions:", generated_count)
        print("Simulated payments:", simulated_count)
        print("Failed payments:", failed_count)
        print("Outcome combinations:", outcome_combinations)
        print("Baseline combinations:", baseline_combinations)
        print("Original configuration loaded:", configuration_loaded)

        if benchmark_result is not None:

            records = benchmark_result["records"]

            print(
                "Benchmark records:",
                len(records),
            )

            print(
                "Evaluation records:",
                int(
                    records["phase"]
                    .eq("evaluation")
                    .sum()
                ),
            )

            print(
                "Benchmark strategies:",
                records["strategy"].nunique(),
            )

            print(
                "Safety violations:",
                int(
                    records["safety_violation"]
                    .sum()
                ),
            )

            print(
                "Adaptive learning updates:",
                int(
                    records["posterior_updated"]
                    .sum()
                ),
            )

            print(
                "Best simulated strategy:",
                benchmark_result[
                    "best_simulated_strategy"
                ],
            )

        else:

            print("Benchmark execution: INCOMPLETE")

        print(
            "Existing files unchanged:",
            before == after,
        )

        print("Persistent learning state modified: False")
        print("Simulation only: True")
        print("Execution authorized: False")
        print("Exact notebook function parity: NOT VERIFIED")
        print("Deployment status: NOT_APPROVED")

        completed = (
            failed == 0
            and configuration_loaded
            and benchmark_result is not None
        )

        print(
            "Overall status:",
            "PASSED" if completed else "FAILED",
        )

        if failed:

            print("\nFAILED CHECKS")

            for name, status in RESULTS:

                if not status:

                    print("-", name)

        print("=" * 90)

    return 0 if completed else 1


if __name__ == "__main__":

    raise SystemExit(main())
