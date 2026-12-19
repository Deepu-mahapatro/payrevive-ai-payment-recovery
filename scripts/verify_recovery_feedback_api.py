"""Verify recovery feedback REST APIs and safety guarantees."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4


DEFAULT_PAYMENT_ID = verification_payment_id()

DEFAULT_BASE_URL = "http://127.0.0.1:8000"

PREFIX = "/api/v1/recovery"


class Verification:

    def __init__(self):

        self.passed = 0

        self.failed = 0

    def check(self, condition, description):

        if condition:

            self.passed += 1

            print(f"[PASSED] {description}")

        else:

            self.failed += 1

            print(f"[FAILED] {description}")

    def summary(self):

        total = self.passed + self.failed

        print("\n" + "=" * 65)

        print("RECOVERY FEEDBACK API VERIFICATION")

        print("=" * 65)

        print(f"Total checks  : {total}")

        print(f"Passed        : {self.passed}")

        print(f"Failed        : {self.failed}")

        print(
            "Status        : "
            + (
                "PASSED"
                if self.failed == 0
                else "FAILED"
            )
        )

        return 0 if self.failed == 0 else 1


def request(
    base_url,
    path,
    method="GET",
):

    url = base_url.rstrip("/") + path

    req = Request(
        url,
        method=method,
        headers={
            "Accept": "application/json",
        },
    )

    try:

        with urlopen(req, timeout=60) as response:

            status = response.status

            headers = dict(response.headers.items())

            raw = response.read()

    except HTTPError as exc:

        status = exc.code

        headers = dict(exc.headers.items())

        raw = exc.read()

    try:

        body = json.loads(raw.decode("utf-8"))

    except (ValueError, UnicodeError):

        body = {}

    return status, headers, body


def verify_no_store(
    verification,
    headers,
    description,
):

    normalized = {
        key.lower(): value.lower()
        for key, value in headers.items()
    }

    verification.check(
        normalized.get("cache-control") == "no-store",
        description,
    )


def verify_safety(
    verification,
    data,
    label,
):

    expected = {
        "simulation_only": True,
        "execution_authorized": False,
        "execution_performed": False,
        "outcome_verified": False,
        "attribution_verified": False,
        "learning_allowed": False,
        "feedback_expected": False,
        "posterior_updated": False,
        "deployment_status": "NOT_APPROVED",
        "learning_mode": "DISABLED",
        "feedback_status": "NOT_ELIGIBLE",
        "recovered_amount_paise": 0,
        "reward": None,
    }

    for field, value in expected.items():

        actual = data.get(field)

        verification.check(
            field in data
            and type(actual) is type(value)
            and actual == value,
            f"{label}: {field} = {value}",
        )


def verify_feedback_data(
    verification,
    data,
    payment_id,
):

    verification.check(
        set(data) == {
            "outcome",
            "observation",
            "feedback",
        },
        "Feedback response contains required sections",
    )

    outcome = data.get("outcome", {})

    observation = data.get("observation", {})

    feedback = data.get("feedback", {})

    verification.check(
        outcome.get("payment_id") == payment_id,
        "Outcome payment identity",
    )

    verification.check(
        observation.get("payment_id") == payment_id,
        "Observation payment identity",
    )

    verification.check(
        feedback.get("payment_id") == payment_id,
        "Feedback payment identity",
    )

    for field in (
        "outcome_id",
        "decision_id",
        "execution_id",
        "selected_action",
        "effective_action",
        "outcome_source",
        "outcome_status",
    ):

        verification.check(
            field in outcome
            and field in feedback
            and outcome[field] == feedback[field],
            f"Outcome and feedback identity: {field}",
        )

    verification.check(
        outcome.get("outcome_source") == "DATABASE",
        "Permanent outcome source",
    )

    verification.check(
        outcome.get("outcome_status") in {
            "STOPPED",
            "BLOCKED",
        },
        "Protected outcome classification",
    )

    verification.check(
        outcome.get("currency")
        == observation.get("currency"),
        "Observation currency consistency",
    )

    verify_safety(
        verification,
        outcome,
        "Outcome",
    )

    verify_safety(
        verification,
        feedback,
        "Feedback",
    )

    for field, expected in {
        "reward_assigned": False,
        "reward_eligible": False,
        "alpha_increment": 0,
        "beta_increment": 0,
    }.items():

        actual = feedback.get(field)

        verification.check(
            field in feedback
            and type(actual) is type(expected)
            and actual == expected,
            f"Reward protection: {field}",
        )


def verify_configuration(
    verification,
    base_url,
):

    status, _, body = request(
        base_url,
        "/openapi.json",
    )

    verification.check(
        status == 200,
        "OpenAPI schema available",
    )

    paths = body.get("paths", {})

    expected_paths = {
        PREFIX + "/feedback/health",
        PREFIX + "/feedback",
        PREFIX + "/feedback/{payment_id}",
        PREFIX + "/outcomes/{payment_id}",
    }

    for path in sorted(expected_paths):

        verification.check(
            path in paths,
            f"Registered endpoint: {path}",
        )

        verification.check(
            set(paths.get(path, {})) == {"get"},
            f"Read-only endpoint: {path}",
        )

    actual_paths = {
        path
        for path in paths
        if path.startswith(PREFIX + "/feedback")
        or path.startswith(PREFIX + "/outcomes")
    }

    verification.check(
        actual_paths == expected_paths,
        "Exactly four feedback API endpoints",
    )


def verify_health(
    verification,
    base_url,
):

    status, headers, body = request(
        base_url,
        PREFIX + "/feedback/health",
    )

    verification.check(
        status == 200,
        "Feedback health HTTP status",
    )

    verification.check(
        body.get("service") == "recovery_feedback",
        "Feedback service identity",
    )

    verification.check(
        body.get("status") == "healthy",
        "Feedback subsystem healthy",
    )

    for field in (
        "database_available",
        "redis_available",
        "rabbitmq_available",
        "feedback_queue_available",
    ):

        verification.check(
            body.get(field) is True,
            f"Health: {field}",
        )

    verification.check(
        body.get("feedback_queue_consumers", 0) >= 1,
        "Feedback worker consumer available",
    )

    for field, expected in {
        "simulation_only": True,
        "execution_authorized": False,
        "learning_allowed": False,
        "live_learning_enabled": False,
        "posterior_updates_enabled": False,
        "learning_mode": "DISABLED",
        "deployment_status": "NOT_APPROVED",
    }.items():

        verification.check(
            body.get(field) == expected,
            f"Health safety: {field}",
        )

    verify_no_store(
        verification,
        headers,
        "Health response caching disabled",
    )


def verify_queries(
    verification,
    base_url,
    payment_id,
):

    feedback_path = (
        PREFIX + "/feedback/" + payment_id
    )

    outcome_path = (
        PREFIX + "/outcomes/" + payment_id
    )

    status, headers, body = request(
        base_url,
        feedback_path,
    )

    verification.check(
        status == 200,
        "Individual feedback retrieval",
    )

    verify_no_store(
        verification,
        headers,
        "Feedback response caching disabled",
    )

    verification.check(
        body.get("source") in {
            "database",
            "redis",
        },
        "Valid feedback retrieval source",
    )

    original_data = body.get("data", {})

    verify_feedback_data(
        verification,
        original_data,
        payment_id,
    )

    status, headers, outcome = request(
        base_url,
        outcome_path,
    )

    verification.check(
        status == 200,
        "Individual outcome retrieval",
    )

    verify_no_store(
        verification,
        headers,
        "Outcome response caching disabled",
    )

    verification.check(
        outcome.get("outcome")
        == original_data.get("outcome"),
        "Outcome endpoint matches feedback endpoint",
    )

    verification.check(
        outcome.get("observation")
        == original_data.get("observation"),
        "Observation endpoint consistency",
    )

    status, _, repeated = request(
        base_url,
        feedback_path,
    )

    verification.check(
        status == 200,
        "Repeated feedback retrieval",
    )

    verification.check(
        repeated.get("source") == "redis",
        "Repeated retrieval uses validated Redis cache",
    )

    verification.check(
        repeated.get("data") == original_data,
        "Repeated retrieval preserves committed data",
    )

    return original_data


def verify_pagination(
    verification,
    base_url,
):

    status, headers, body = request(
        base_url,
        PREFIX + "/feedback?limit=1&offset=0",
    )

    verification.check(
        status == 200,
        "Paginated feedback retrieval",
    )

    verify_no_store(
        verification,
        headers,
        "List response caching disabled",
    )

    total = body.get("total", 0)

    items = body.get("items", [])

    verification.check(
        total >= 1,
        "Permanent feedback records available",
    )

    verification.check(
        body.get("limit") == 1,
        "Pagination limit",
    )

    verification.check(
        body.get("offset") == 0,
        "Pagination offset",
    )

    verification.check(
        len(items) == 1,
        "Pagination page size",
    )

    verification.check(
        body.get("has_more") == (total > 1),
        "Pagination continuation indicator",
    )

    for item in items:

        payment_id = item.get(
            "outcome", {}
        ).get("payment_id")

        verify_feedback_data(
            verification,
            item,
            payment_id,
        )

    if total <= 100000:

        status, _, empty_page = request(
            base_url,
            PREFIX + f"/feedback?limit=1&offset={total}",
        )

        verification.check(
            status == 200,
            "Out-of-range page retrieval",
        )

        verification.check(
            empty_page.get("items") == [],
            "Out-of-range page is empty",
        )

        verification.check(
            empty_page.get("has_more") is False,
            "Empty page has no continuation",
        )

    for outcome_status in ("STOPPED", "BLOCKED"):

        status, _, filtered = request(
            base_url,
            PREFIX
            + "/feedback?limit=100"
            + f"&outcome_status={outcome_status}",
        )

        verification.check(
            status == 200,
            f"Outcome filter: {outcome_status}",
        )

        verification.check(
            all(
                item.get("outcome", {}).get(
                    "outcome_status"
                ) == outcome_status
                for item in filtered.get("items", [])
            ),
            f"Filtered records match {outcome_status}",
        )

    return total


def verify_invalid_requests(
    verification,
    base_url,
    payment_id,
):

    invalid_paths = [
        "/feedback?limit=0",
        "/feedback?limit=101",
        "/feedback?limit=abc",
        "/feedback?offset=-1",
        "/feedback?offset=100001",
        "/feedback?offset=abc",
        "/feedback?outcome_status=SUCCESS",
        "/feedback?outcome_status=FAILED",
        "/feedback?outcome_status=SIMULATED",
        "/feedback/invalid-payment",
        "/outcomes/invalid-payment",
        "/feedback/pay_",
        "/outcomes/pay_",
    ]

    for path in invalid_paths:

        status, _, _ = request(
            base_url,
            PREFIX + path,
        )

        verification.check(
            status == 422,
            f"Invalid request rejected: {path}",
        )

    missing_id = "pay_missing_" + uuid4().hex

    for resource in ("feedback", "outcomes"):

        status, _, _ = request(
            base_url,
            PREFIX + f"/{resource}/{missing_id}",
        )

        verification.check(
            status == 404,
            f"Missing {resource} returns HTTP 404",
        )

    for method in ("POST", "PUT", "PATCH", "DELETE"):

        status, _, _ = request(
            base_url,
            PREFIX + "/feedback/" + payment_id,
            method=method,
        )

        verification.check(
            status == 405,
            f"Unsupported mutation rejected: {method}",
        )


def verify_final_consistency(
    verification,
    base_url,
    payment_id,
    original_data,
    original_total,
):

    status, _, feedback = request(
        base_url,
        PREFIX + "/feedback/" + payment_id,
    )

    verification.check(
        status == 200,
        "Final feedback retrieval",
    )

    verification.check(
        feedback.get("data") == original_data,
        "Stored feedback remained unchanged",
    )

    status, _, listing = request(
        base_url,
        PREFIX + "/feedback?limit=1",
    )

    verification.check(
        status == 200,
        "Final feedback listing",
    )

    verification.check(
        listing.get("total") == original_total,
        "Feedback record count remained unchanged",
    )


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--mode",
        choices=["configuration", "all"],
        default="all",
    )

    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
    )

    parser.add_argument(
        "--payment-id",
        default=DEFAULT_PAYMENT_ID,
    )

    args = parser.parse_args()

    verification = Verification()

    try:

        verify_configuration(
            verification,
            args.base_url,
        )

        if args.mode == "all":

            verify_health(
                verification,
                args.base_url,
            )

            original_data = verify_queries(
                verification,
                args.base_url,
                args.payment_id,
            )

            original_total = verify_pagination(
                verification,
                args.base_url,
            )

            verify_invalid_requests(
                verification,
                args.base_url,
                args.payment_id,
            )

            verify_final_consistency(
                verification,
                args.base_url,
                args.payment_id,
                original_data,
                original_total,
            )

    except Exception as exc:

        verification.check(
            False,
            f"Unexpected verification error: {exc}",
        )

    return verification.summary()


if __name__ == "__main__":

    raise SystemExit(main())