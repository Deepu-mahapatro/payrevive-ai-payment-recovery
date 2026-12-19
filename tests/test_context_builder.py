
"""Verify recovery context construction and boundaries."""

import json

from copy import deepcopy
from itertools import product

import pytest

from app.core.constants import FAILURE_CAUSES

from app.recovery.context_builder import build_context


@pytest.mark.unit
def test_context_structure(payment_context):

    result = build_context(payment_context)

    assert "context" in result

    assert "context_key" in result

    assert len(
        json.loads(result["context_key"])
    ) == 6


@pytest.mark.regression
def test_reference_context(payment_context):

    result = build_context(payment_context)

    expected = [
        "NETWORK_TRANSIENT",
        "CARD",
        "HIGH",
        "MEDIUM",
        "MEDIUM",
        "FIRST",
    ]

    assert json.loads(
        result["context_key"]
    ) == expected


@pytest.mark.unit
@pytest.mark.parametrize(
    "method,expected",
    [
        ("card", "CARD"),
        ("upi", "UPI"),
        ("netbanking", "NETBANKING"),
        ("wallet", "WALLET"),
        ("unknown", "OTHER"),
    ],
)
def test_payment_method_context(
    payment_context,
    method,
    expected,
):

    payment_context["payment_method"] = method

    result = build_context(payment_context)

    assert json.loads(
        result["context_key"]
    )[1] == expected


@pytest.mark.unit
@pytest.mark.parametrize(
    "rate,expected",
    [
        (0.0, "LOW"),
        (0.49, "LOW"),
        (0.50, "MEDIUM"),
        (0.8499, "MEDIUM"),
        (0.85, "HIGH"),
        (1.0, "HIGH"),
    ],
)
def test_bank_reliability(
    payment_context,
    rate,
    expected,
):

    payment_context["bank_success_rate_1h"] = rate

    result = build_context(payment_context)

    assert json.loads(
        result["context_key"]
    )[2] == expected


@pytest.mark.unit
@pytest.mark.parametrize(
    "rate,expected",
    [
        (0.0, "LOW"),
        (0.49, "LOW"),
        (0.50, "MEDIUM"),
        (0.8499, "MEDIUM"),
        (0.85, "HIGH"),
        (1.0, "HIGH"),
    ],
)
def test_customer_reliability(
    payment_context,
    rate,
    expected,
):

    payment_context[
        "customer_success_rate_30d"
    ] = rate

    result = build_context(payment_context)

    assert json.loads(
        result["context_key"]
    )[3] == expected


@pytest.mark.unit
@pytest.mark.parametrize(
    "amount,expected",
    [
        (1.0, "LOW"),
        (651.87, "LOW"),
        (651.88, "MEDIUM"),
        (1000.0, "MEDIUM"),
        (1832.58, "MEDIUM"),
        (1832.59, "HIGH"),
        (10000.0, "HIGH"),
    ],
)
def test_amount_bucket(
    payment_context,
    amount,
    expected,
):

    payment_context["amount"] = amount

    result = build_context(payment_context)

    assert json.loads(
        result["context_key"]
    )[4] == expected


@pytest.mark.unit
@pytest.mark.parametrize(
    "attempt,expected",
    [
        (1, "FIRST"),
        (2, "SUBSEQUENT"),
        (3, "SUBSEQUENT"),
        (10, "SUBSEQUENT"),
    ],
)
def test_attempt_bucket(
    payment_context,
    attempt,
    expected,
):

    payment_context["attempt_number"] = attempt

    result = build_context(payment_context)

    assert json.loads(
        result["context_key"]
    )[5] == expected


@pytest.mark.unit
def test_context_reproducibility(payment_context):

    first = build_context(payment_context)

    second = build_context(payment_context)

    assert first == second


@pytest.mark.unit
def test_context_input_integrity(payment_context):

    original = deepcopy(payment_context)

    build_context(payment_context)

    assert payment_context == original


METHODS = {
    "card": "CARD",
    "upi": "UPI",
    "netbanking": "NETBANKING",
    "wallet": "WALLET",
    "unknown": "OTHER",
}

RELIABILITY_LEVELS = {
    0.25: "LOW",
    0.65: "MEDIUM",
    0.95: "HIGH",
}

AMOUNT_LEVELS = {
    100.0: "LOW",
    1000.0: "MEDIUM",
    5000.0: "HIGH",
}

ATTEMPT_LEVELS = {
    1: "FIRST",
    2: "SUBSEQUENT",
}


CONTEXT_COMBINATIONS = list(
    product(
        FAILURE_CAUSES,
        METHODS,
        RELIABILITY_LEVELS,
        RELIABILITY_LEVELS,
        AMOUNT_LEVELS,
        ATTEMPT_LEVELS,
    )
)


@pytest.mark.regression
@pytest.mark.parametrize(
    "cause,method,bank,customer,amount,attempt",
    CONTEXT_COMBINATIONS,
)
def test_exhaustive_context_combinations(
    cause,
    method,
    bank,
    customer,
    amount,
    attempt,
):

    payment = {
        "predicted_cause": cause,
        "payment_method": method,
        "bank_success_rate_1h": bank,
        "customer_success_rate_30d": customer,
        "amount": amount,
        "attempt_number": attempt,
    }

    expected = [
        cause,
        METHODS[method],
        RELIABILITY_LEVELS[bank],
        RELIABILITY_LEVELS[customer],
        AMOUNT_LEVELS[amount],
        ATTEMPT_LEVELS[attempt],
    ]

    original = deepcopy(payment)

    result = build_context(payment)

    assert json.loads(
        result["context_key"]
    ) == expected

    assert result["context_key"] == json.dumps(
        expected,
        separators=(",", ":"),
    )

    assert payment == original
