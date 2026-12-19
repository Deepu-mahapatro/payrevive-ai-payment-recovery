
"""Run standalone synthetic payment failure simulation."""

import argparse
from pathlib import Path

import pandas as pd

from app.simulation.transaction_generator import (
    validate_transactions,
)

from app.simulation.failure_simulator import (
    simulate_payment_failures,
    validate_complete_transactions,
)


def parse_arguments():
    """Read command-line arguments."""

    parser = argparse.ArgumentParser(
        description="Simulate synthetic payment failures."
    )

    parser.add_argument(
        "--input",
        type=Path,
        default=Path(
            "simulation_outputs/synthetic_transactions.csv"
        ),
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=Path(
            "simulation_outputs/simulated_payments.csv"
        ),
    )

    parser.add_argument(
        "--seed",
        type=int,
        default=42,
    )

    return parser.parse_args()


def main():
    """Simulate payment statuses and error information."""

    args = parse_arguments()

    if not args.input.is_file():
        raise FileNotFoundError(args.input)

    if args.output.exists():
        raise FileExistsError(
            f"Output already exists: {args.output}"
        )

    transactions = pd.read_csv(args.input)

    validate_transactions(transactions)

    simulated = simulate_payment_failures(
        transactions,
        seed=args.seed,
    )

    validate_complete_transactions(simulated)

    args.output.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    simulated.to_csv(
        args.output,
        index=False,
        mode="x",
    )

    successful = simulated[
        simulated["status"] == "captured"
    ]

    failed = simulated[
        simulated["status"] == "failed"
    ]

    failure_rate = len(failed) / len(simulated)

    print("=" * 75)
    print("PAYMENT FAILURE SIMULATION")
    print("=" * 75)

    print("Total payments:", len(simulated))
    print("Successful payments:", len(successful))
    print("Failed payments:", len(failed))
    print("Transaction columns:", len(simulated.columns))
    print("Failure rate:", f"{failure_rate:.2%}")

    print("\nFailure cause distribution:")

    print(
        failed["true_cause"]
        .value_counts()
        .to_string()
    )

    print("\nScenario status distribution:")

    print(
        pd.crosstab(
            simulated["scenario"],
            simulated["status"],
        ).to_string()
    )

    print("\nOutput file:", args.output.resolve())
    print("Simulation only: True")
    print("Execution authorized: False")
    print("Overall status: PASSED")

    print("=" * 75)


if __name__ == "__main__":
    main()
