
"""Scenario-aware synthetic payment failure simulation."""

from pathlib import Path

import numpy as np
import pandas as pd

from app.core.constants import FAILURE_CAUSES

from app.simulation.transaction_generator import (
    DEFAULT_REFERENCE_PATH,
    DEFAULT_SEED,
    PAYMENT_METHODS,
    SUPPORTED_SCENARIOS,
    TRANSACTION_COLUMNS,
    validate_integer,
    validate_transactions,
)


CAPTURED_STATUS = "captured"
FAILED_STATUS = "failed"

PAYMENT_STATUSES = (
    CAPTURED_STATUS,
    FAILED_STATUS,
)

ERROR_COLUMNS = (
    "error_code",
    "error_source",
    "error_step",
    "error_reason",
    "true_cause",
)

COMPLETE_TRANSACTION_COLUMNS = (
    "payment_id",
    "order_id",
    "customer_id",
    "merchant_id",
    "bank_id",
    "payment_method",
    "amount",
    "currency",
    "timestamp",
    "status",
    "error_code",
    "error_source",
    "error_step",
    "error_reason",
    "true_cause",
    "scenario",
    "seed",
)

REFERENCE_COLUMNS = (
    "payment_method",
    "scenario",
    "status",
    *ERROR_COLUMNS,
)


class FailureSimulationError(ValueError):
    """Represent invalid failure simulation data."""


def load_failure_reference(
    reference_path=DEFAULT_REFERENCE_PATH,
):
    """Load and validate empirical failure records."""

    path = Path(reference_path)

    if not path.is_file():
        raise FileNotFoundError(path)

    reference = pd.read_csv(
        path,
        usecols=list(REFERENCE_COLUMNS),
    )

    if reference.empty:
        raise FailureSimulationError(
            "Reference dataset is empty."
        )

    reference["status"] = (
        reference["status"]
        .astype("string")
        .str.strip()
        .str.lower()
    )

    if not reference["status"].isin(
        PAYMENT_STATUSES
    ).all():
        raise FailureSimulationError(
            "Unsupported payment status."
        )

    if not reference["payment_method"].isin(
        PAYMENT_METHODS
    ).all():
        raise FailureSimulationError(
            "Unsupported payment method."
        )

    if not reference["scenario"].isin(
        SUPPORTED_SCENARIOS
    ).all():
        raise FailureSimulationError(
            "Unsupported reference scenario."
        )

    failed = reference[
        reference["status"] == FAILED_STATUS
    ]

    captured = reference[
        reference["status"] == CAPTURED_STATUS
    ]

    if failed.empty or captured.empty:
        raise FailureSimulationError(
            "Both payment statuses are required."
        )

    if set(failed["true_cause"]) != set(FAILURE_CAUSES):
        raise FailureSimulationError(
            "Incomplete failure cause coverage."
        )

    if failed[list(ERROR_COLUMNS)].isna().any().any():
        raise FailureSimulationError(
            "Missing failed payment error details."
        )

    for column in ERROR_COLUMNS:

        if not failed[column].map(
            lambda value: (
                isinstance(value, str)
                and bool(value.strip())
            )
        ).all():
            raise FailureSimulationError(
                f"Invalid error field: {column}"
            )

    if not captured[list(ERROR_COLUMNS)].isna().all().all():
        raise FailureSimulationError(
            "Captured payments contain error details."
        )

    return reference


def calculate_failure_probabilities(reference):
    """Calculate failure rates by scenario and method."""

    probabilities = {}

    for scenario in SUPPORTED_SCENARIOS:

        for method in PAYMENT_METHODS:

            subset = reference[
                (reference["scenario"] == scenario)
                & (reference["payment_method"] == method)
            ]

            if subset.empty:
                raise FailureSimulationError(
                    f"Missing reference group: {scenario}, {method}"
                )

            probability = float(
                subset["status"].eq(FAILED_STATUS).mean()
            )

            probabilities[(scenario, method)] = probability

    return probabilities


def calculate_cause_probabilities(reference):
    """Calculate failure cause probabilities by scenario."""

    failed = reference[
        reference["status"] == FAILED_STATUS
    ]

    probabilities = {}

    for scenario in SUPPORTED_SCENARIOS:

        subset = failed[
            failed["scenario"] == scenario
        ]

        if subset.empty:
            raise FailureSimulationError(
                f"No failed records for {scenario}"
            )

        counts = (
            subset["true_cause"]
            .value_counts()
            .reindex(FAILURE_CAUSES, fill_value=0)
            .to_numpy(dtype=float)
        )

        probabilities[scenario] = (
            counts / counts.sum()
        )

    return probabilities


def build_error_distributions(reference):
    """Preserve observed error mappings and frequencies."""

    failed = reference[
        reference["status"] == FAILED_STATUS
    ]

    distributions = {}

    for cause in FAILURE_CAUSES:

        subset = failed[
            failed["true_cause"] == cause
        ]

        mapping = (
            subset.groupby(
                list(ERROR_COLUMNS),
                dropna=False,
            )
            .size()
            .reset_index(name="count")
            .sort_values(list(ERROR_COLUMNS))
            .reset_index(drop=True)
        )

        if mapping.empty:
            raise FailureSimulationError(
                f"No error mapping for {cause}"
            )

        records = mapping[
            list(ERROR_COLUMNS)
        ].to_dict(orient="records")

        counts = mapping["count"].to_numpy(
            dtype=float
        )

        distributions[cause] = {
            "records": records,
            "probabilities": counts / counts.sum(),
        }

    return distributions


def validate_complete_transactions(
    transactions,
    reference_path=DEFAULT_REFERENCE_PATH,
):
    """Validate complete synthetic transaction records."""

    if not isinstance(transactions, pd.DataFrame):
        raise FailureSimulationError(
            "Transactions must be a DataFrame."
        )

    if tuple(transactions.columns) != COMPLETE_TRANSACTION_COLUMNS:
        raise FailureSimulationError(
            "Unexpected complete transaction schema."
        )

    validate_transactions(
        transactions[list(TRANSACTION_COLUMNS)]
    )

    if not transactions["status"].isin(
        PAYMENT_STATUSES
    ).all():
        raise FailureSimulationError(
            "Invalid payment status."
        )

    failed = transactions[
        transactions["status"] == FAILED_STATUS
    ]

    captured = transactions[
        transactions["status"] == CAPTURED_STATUS
    ]

    if not captured[list(ERROR_COLUMNS)].isna().all().all():
        raise FailureSimulationError(
            "Captured payment contains failure information."
        )

    if failed[list(ERROR_COLUMNS)].isna().any().any():
        raise FailureSimulationError(
            "Failed payment has missing error information."
        )

    if not failed["true_cause"].isin(
        FAILURE_CAUSES
    ).all():
        raise FailureSimulationError(
            "Invalid failure cause."
        )

    reference = load_failure_reference(
        reference_path
    )

    reference_failed = reference[
        reference["status"] == FAILED_STATUS
    ]

    valid_mappings = set(
        reference_failed[list(ERROR_COLUMNS)]
        .itertuples(index=False, name=None)
    )

    actual_mappings = set(
        failed[list(ERROR_COLUMNS)]
        .itertuples(index=False, name=None)
    )

    if not actual_mappings.issubset(valid_mappings):
        raise FailureSimulationError(
            "Unsupported failure error mapping."
        )


def simulate_payment_failures(
    transactions,
    seed=DEFAULT_SEED,
    reference_path=DEFAULT_REFERENCE_PATH,
):
    """Generate payment statuses and synthetic failure details."""

    validate_transactions(transactions)

    seed = validate_integer(
        seed,
        "seed",
        minimum=0,
    )

    reference = load_failure_reference(
        reference_path
    )

    failure_probabilities = (
        calculate_failure_probabilities(reference)
    )

    cause_probabilities = (
        calculate_cause_probabilities(reference)
    )

    error_distributions = (
        build_error_distributions(reference)
    )

    # Separate random stream from transaction generation.
    rng = np.random.default_rng(
        np.random.SeedSequence([seed, 1])
    )

    output = transactions.copy(deep=True)

    probabilities = np.array([
        failure_probabilities[(scenario, method)]

        for scenario, method in zip(
            output["scenario"],
            output["payment_method"],
        )
    ])

    failure_mask = (
        rng.random(len(output)) < probabilities
    )

    output["status"] = np.where(
        failure_mask,
        FAILED_STATUS,
        CAPTURED_STATUS,
    )

    for column in ERROR_COLUMNS:
        output[column] = None

    error_positions = {
        column: output.columns.get_loc(column)
        for column in ERROR_COLUMNS
    }

    scenario_values = output["scenario"].to_numpy()

    # Sample failure causes and observed error mappings.
    for position in np.flatnonzero(failure_mask):

        scenario = scenario_values[position]

        cause = str(
            rng.choice(
                FAILURE_CAUSES,
                p=cause_probabilities[scenario],
            )
        )

        distribution = error_distributions[cause]

        mapping_index = int(
            rng.choice(
                len(distribution["records"]),
                p=distribution["probabilities"],
            )
        )

        mapping = distribution["records"][
            mapping_index
        ]

        for column in ERROR_COLUMNS:

            output.iat[
                position,
                error_positions[column],
            ] = mapping[column]

    output = output[
        list(COMPLETE_TRANSACTION_COLUMNS)
    ]

    validate_complete_transactions(
        output,
        reference_path=reference_path,
    )

    return output
