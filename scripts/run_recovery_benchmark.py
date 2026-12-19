
"""Run standalone recovery strategy benchmarking."""

import argparse
import json

from pathlib import Path

import pandas as pd

from app.simulation.scenario_manager import (
    ScenarioManager,
    SIMULATION_SCENARIOS,
    load_configuration_file,
)

from app.simulation.benchmark import (
    run_benchmark,
    DEFAULT_SEEDS,
    DEFAULT_WARMUP_FRACTION,
)


def parse_arguments():
    """Read command-line arguments."""

    parser = argparse.ArgumentParser(
        description="Benchmark payment recovery strategies."
    )

    parser.add_argument(
        "--input",
        type=Path,
        required=True,
    )

    parser.add_argument(
        "--config",
        type=Path,
        required=True,
    )

    parser.add_argument(
        "--scenario",
        choices=SIMULATION_SCENARIOS,
        default="baseline",
    )

    parser.add_argument(
        "--seeds",
        type=int,
        nargs="+",
        default=list(DEFAULT_SEEDS),
    )

    parser.add_argument(
        "--warmup-fraction",
        type=float,
        default=DEFAULT_WARMUP_FRACTION,
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=None,
    )

    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(
            "simulation_outputs/benchmark"
        ),
    )

    return parser.parse_args()


def create_scenario_manager(configuration):
    """Create the simulation configuration manager."""

    required = {
        "base_config",
        "cause_probabilities",
        "action_parameters",
        "rule_preferences",
    }

    missing = required - set(configuration)

    if missing:
        raise ValueError(
            f"Missing configuration fields: {sorted(missing)}"
        )

    return ScenarioManager(
        base_config=configuration["base_config"],
        cause_probabilities=configuration[
            "cause_probabilities"
        ],
        action_parameters=configuration[
            "action_parameters"
        ],
        scenario_overrides=configuration.get(
            "scenario_overrides",
            {},
        ),
    )


def export_results(result, output_dir):
    """Export benchmark records and performance summaries."""

    output_dir.mkdir(
        parents=True,
        exist_ok=False,
    )

    records = result["records"].copy(deep=True)

    records["eligible_actions"] = records[
        "eligible_actions"
    ].map(json.dumps)

    records.to_csv(
        output_dir / "benchmark_records.csv",
        index=False,
    )

    result["seed_metrics"].to_csv(
        output_dir / "seed_metrics.csv",
        index=False,
    )

    result["summary"].to_csv(
        output_dir / "strategy_summary.csv",
        index=False,
    )

    metadata = {
        "scenario": result["scenario"],
        "seeds": result["seeds"],
        "total_records": len(result["records"]),
        "evaluation_records": int(
            result["records"]["phase"]
            .eq("evaluation")
            .sum()
        ),
        "best_simulated_strategy": result[
            "best_simulated_strategy"
        ],
        "simulation_only": True,
        "execution_authorized": False,
        "automatic_payment_retry_allowed": False,
        "deployment_status": "NOT_APPROVED",
    }

    with (
        output_dir / "benchmark_metadata.json"
    ).open(
        "w",
        encoding="utf-8",
    ) as file:

        json.dump(
            metadata,
            file,
            indent=4,
            allow_nan=False,
        )

    return metadata


def main():
    """Execute standalone recovery benchmarking."""

    args = parse_arguments()

    if not args.input.is_file():
        raise FileNotFoundError(args.input)

    if args.output_dir.exists():
        raise FileExistsError(
            f"Output directory already exists: {args.output_dir}"
        )

    configuration = load_configuration_file(
        args.config
    )

    manager = create_scenario_manager(
        configuration
    )

    episodes = pd.read_csv(args.input)

    if args.limit is not None:

        if args.limit < 2:
            raise ValueError(
                "Episode limit must be at least two."
            )

        episodes = episodes.head(
            args.limit
        ).copy(deep=True)

    print("=" * 75)
    print("RECOVERY STRATEGY BENCHMARK")
    print("=" * 75)

    print("Input dataset:", args.input)
    print("Input episodes:", len(episodes))
    print("Scenario:", args.scenario)
    print("Seeds:", args.seeds)
    print("Warmup fraction:", args.warmup_fraction)

    result = run_benchmark(
        episodes=episodes,
        scenario_manager=manager,
        rule_preferences=configuration[
            "rule_preferences"
        ],
        scenario=args.scenario,
        seeds=args.seeds,
        warmup_fraction=args.warmup_fraction,
    )

    metadata = export_results(
        result,
        args.output_dir,
    )

    print("\nSTRATEGY PERFORMANCE")

    print(
        result["summary"]
        .round(4)
        .to_string(index=False)
    )

    print("\nFINAL BENCHMARK SUMMARY")

    for key, value in metadata.items():

        print(f"{key}: {value}")

    print("\nOutput directory:", args.output_dir.resolve())
    print("Overall status: PASSED")
    print("=" * 75)


if __name__ == "__main__":
    main()
