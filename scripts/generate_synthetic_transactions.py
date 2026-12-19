
"""Generate standalone synthetic payment transactions."""

import argparse
from pathlib import Path

from app.simulation.transaction_generator import (
    generate_transactions,
    validate_transactions,
    SUPPORTED_SCENARIOS,
)


def parse_arguments():
    """Read command-line arguments."""

    parser = argparse.ArgumentParser(
        description="Generate synthetic payment transactions."
    )

    parser.add_argument(
        "--count",
        type=int,
        default=1000,
    )

    parser.add_argument(
        "--seed",
        type=int,
        default=42,
    )

    parser.add_argument(
        "--scenario",
        choices=SUPPORTED_SCENARIOS,
        default="baseline",
    )

    parser.add_argument(
        "--batch-id",
        default="standalone",
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=Path(
            "simulation_outputs/synthetic_transactions.csv"
        ),
    )

    return parser.parse_args()


def main():
    """Generate and export synthetic transactions."""

    args = parse_arguments()

    output_path = args.output

    if output_path.exists():
        raise FileExistsError(
            f"Output already exists: {output_path}"
        )

    transactions = generate_transactions(
        count=args.count,
        seed=args.seed,
        scenario=args.scenario,
        batch_id=args.batch_id,
    )

    validate_transactions(transactions)

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    transactions.to_csv(
        output_path,
        index=False,
        mode="x",
    )

    print("=" * 75)
    print("SYNTHETIC TRANSACTION GENERATION")
    print("=" * 75)

    print("Generated records:", len(transactions))
    print("Transaction columns:", len(transactions.columns))
    print("Scenario:", args.scenario)
    print("Seed:", args.seed)

    print("\nPayment method distribution:")

    print(
        transactions["payment_method"]
        .value_counts()
        .to_string()
    )

    print("\nAmount statistics:")

    print(
        transactions["amount"]
        .describe()
        .round(2)
        .to_string()
    )

    print("\nOutput file:", output_path.resolve())
    print("Simulation only: True")
    print("Execution authorized: False")
    print("Overall status: PASSED")

    print("=" * 75)


if __name__ == "__main__":
    main()
