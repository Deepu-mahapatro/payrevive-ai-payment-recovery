"""Reproducible synthetic payment transaction generation."""

from datetime import datetime, timedelta, timezone
from numbers import Integral
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import numpy as np
import pandas as pd

from app.core.paths import DATA_DIR


DEFAULT_SEED = 42

DEFAULT_REFERENCE_PATH = (
    DATA_DIR / "raw" / "payment_transactions.csv"
)

DEFAULT_START_TIME = datetime(
    2025, 1, 1, tzinfo=timezone.utc
)

PAYMENT_METHODS = (
    "upi",
    "card",
    "netbanking",
    "wallet",
)

SUPPORTED_SCENARIOS = (
    "baseline",
    "maintenance",
    "bank_outage",
)

TRANSACTION_COLUMNS = (
    "payment_id",
    "order_id",
    "customer_id",
    "merchant_id",
    "bank_id",
    "payment_method",
    "amount",
    "currency",
    "timestamp",
    "scenario",
    "seed",
)


class TransactionGenerationError(ValueError):
    """Raised when transaction generation input is invalid."""


def validate_integer(value, name, minimum=1):
    """Validate integer configuration values."""

    if (
        isinstance(value, (bool, np.bool_))
        or not isinstance(value, Integral)
        or value < minimum
    ):
        raise TransactionGenerationError(
            f"Invalid {name}: expected integer >= {minimum}"
        )

    return int(value)


def load_reference_transactions(
    reference_path=DEFAULT_REFERENCE_PATH,
):
    """Load the empirical payment distribution."""

    path = Path(reference_path)

    if not path.is_file():
        raise FileNotFoundError(path)

    reference = pd.read_csv(
        path,
        usecols=[
            "payment_method",
            "amount",
            "currency",
        ],
    )

    if reference.empty:
        raise TransactionGenerationError(
            "Reference dataset is empty."
        )

    if not reference["payment_method"].isin(
        PAYMENT_METHODS
    ).all():
        raise TransactionGenerationError(
            "Unsupported reference payment method."
        )

    amounts = pd.to_numeric(
        reference["amount"],
        errors="raise",
    )

    if (
        not np.isfinite(amounts).all()
        or not amounts.gt(0).all()
    ):
        raise TransactionGenerationError(
            "Invalid reference payment amounts."
        )

    if not reference["currency"].eq("INR").all():
        raise TransactionGenerationError(
            "Unsupported reference currency."
        )

    reference["amount"] = amounts

    return reference


def create_identifier(prefix, namespace, index):
    """Create a deterministic synthetic identifier."""

    value = uuid5(
        NAMESPACE_URL,
        f"payment-simulation:{prefix}:{namespace}:{index}",
    )

    return f"sim_{prefix}_{value.hex}"


def validate_transactions(transactions):
    """Validate generated transaction records."""

    if not isinstance(transactions, pd.DataFrame):
        raise TransactionGenerationError(
            "Transactions must be a DataFrame."
        )

    if tuple(transactions.columns) != TRANSACTION_COLUMNS:
        raise TransactionGenerationError(
            "Unexpected transaction schema."
        )

    if transactions.empty:
        raise TransactionGenerationError(
            "No transactions available."
        )

    if transactions.isna().any().any():
        raise TransactionGenerationError(
            "Missing transaction values."
        )

    identifiers = {
        "payment_id": "sim_pay_",
        "order_id": "sim_order_",
        "customer_id": "sim_customer_",
        "merchant_id": "sim_merchant_",
        "bank_id": "sim_bank_",
    }

    for column, prefix in identifiers.items():

        if not transactions[column].map(
            lambda value: (
                isinstance(value, str)
                and value.startswith(prefix)
                and len(value) > len(prefix)
            )
        ).all():
            raise TransactionGenerationError(
                f"Invalid identifier: {column}"
            )

    for column in ("payment_id", "order_id"):

        if not transactions[column].is_unique:
            raise TransactionGenerationError(
                f"Duplicate identifier: {column}"
            )

    if not transactions["payment_method"].isin(
        PAYMENT_METHODS
    ).all():
        raise TransactionGenerationError(
            "Invalid payment method."
        )

    amounts = transactions["amount"]

    if (
        not pd.api.types.is_numeric_dtype(amounts)
        or pd.api.types.is_bool_dtype(amounts)
        or not np.isfinite(amounts).all()
        or not amounts.gt(0).all()
    ):
        raise TransactionGenerationError(
            "Invalid transaction amount."
        )

    if not transactions["currency"].eq("INR").all():
        raise TransactionGenerationError(
            "Invalid transaction currency."
        )

    if not transactions["scenario"].isin(
        SUPPORTED_SCENARIOS
    ).all():
        raise TransactionGenerationError(
            "Unsupported transaction scenario."
        )

    for seed in transactions["seed"]:
        validate_integer(seed, "seed", minimum=0)

    timestamps = pd.to_datetime(
        transactions["timestamp"],
        utc=True,
        errors="raise",
        format="mixed",
    )

    if timestamps.isna().any():
        raise TransactionGenerationError(
            "Invalid transaction timestamp."
        )

    if not timestamps.is_monotonic_increasing:
        raise TransactionGenerationError(
            "Transactions must be chronologically ordered."
        )


def generate_transactions(
    count=1000,
    seed=DEFAULT_SEED,
    scenario="baseline",
    start_time=DEFAULT_START_TIME,
    duration_days=30,
    customer_count=1000,
    merchant_count=50,
    bank_count=10,
    batch_id="default",
    reference_path=DEFAULT_REFERENCE_PATH,
):
    """Generate synthetic transactions without writing files."""

    count = validate_integer(count, "count")
    seed = validate_integer(seed, "seed", minimum=0)

    duration_days = validate_integer(
        duration_days, "duration_days"
    )

    customer_count = validate_integer(
        customer_count, "customer_count"
    )

    merchant_count = validate_integer(
        merchant_count, "merchant_count"
    )

    bank_count = validate_integer(
        bank_count, "bank_count"
    )

    if (
        not isinstance(scenario, str)
        or scenario not in SUPPORTED_SCENARIOS
    ):
        raise TransactionGenerationError(
            "Unsupported scenario."
        )

    if (
        not isinstance(batch_id, str)
        or not batch_id.strip()
    ):
        raise TransactionGenerationError(
            "Invalid batch identifier."
        )

    if (
        not isinstance(start_time, datetime)
        or start_time.utcoffset() is None
    ):
        raise TransactionGenerationError(
            "Start time must be timezone-aware."
        )

    start_time = start_time.astimezone(timezone.utc)

    reference = load_reference_transactions(
        reference_path
    )

    rng = np.random.default_rng(seed)

    # Sample observed payment methods and amounts together.
    indices = rng.integers(
        0, len(reference), size=count
    )

    sampled = reference.iloc[
        indices
    ].reset_index(drop=True)

    # Generate chronological transaction timestamps.
    offsets = np.sort(
        rng.integers(
            0,
            duration_days * 86400,
            size=count,
        )
    )

    customers = rng.integers(
        0, customer_count, size=count
    )

    merchants = rng.integers(
        0, merchant_count, size=count
    )

    banks = rng.integers(
        0, bank_count, size=count
    )

    namespace = (
        f"{seed}:{scenario}:{batch_id}:"
        f"{start_time.isoformat()}"
    )

    records = []

    for index in range(count):

        timestamp = start_time + timedelta(
            seconds=int(offsets[index])
        )

        records.append({
            "payment_id": create_identifier(
                "pay", namespace, index
            ),
            "order_id": create_identifier(
                "order", namespace, index
            ),
            "customer_id": create_identifier(
                "customer", seed, int(customers[index])
            ),
            "merchant_id": create_identifier(
                "merchant", seed, int(merchants[index])
            ),
            "bank_id": create_identifier(
                "bank", seed, int(banks[index])
            ),
            "payment_method": str(
                sampled.at[index, "payment_method"]
            ),
            "amount": round(
                float(sampled.at[index, "amount"]), 2
            ),
            "currency": "INR",
            "timestamp": timestamp.isoformat(),
            "scenario": scenario,
            "seed": seed,
        })

    transactions = pd.DataFrame(
        records,
        columns=TRANSACTION_COLUMNS,
    )

    validate_transactions(transactions)

    return transactions
