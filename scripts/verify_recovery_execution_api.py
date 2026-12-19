"""Verify protected recovery execution APIs."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import json
import sys

from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4


DEFAULT_BASE_URL = "http://127.0.0.1:8000"

DEFAULT_PAYMENT_ID = verification_payment_id()

API_PREFIX = "/api/v1"


SAFETY_FLAGS = {
    "simulation_only": True,
    "recovery_blocked": True,
    "execution_authorized": False,
    "execution_performed": False,
    "gateway_called": False,
    "customer_contacted": False,
    "payment_link_created": False,
    "automatic_payment_retry_allowed": False,
    "manual_review_required": True,
    "learning_allowed": False,
    "feedback_expected": False,
    "deployment_status": "NOT_APPROVED",
}


class Verification:

    def __init__(self):

        self.passed = 0
        self.failed = 0
        self.skipped = 0

    def check(self, name, condition):

        if condition:

            self.passed += 1

            print(f"[PASSED] {name}")

        else:

            self.failed += 1

            print(f"[FAILED] {name}")

    def summary(self):

        total = (
            self.passed
            + self.failed
            + self.skipped
        )

        print("\n" + "=" * 70)

        print(
            "RECOVERY EXECUTION API VERIFICATION SUMMARY"
        )

        print("=" * 70)

        print(f"Total checks: {total}")

        print(f"Passed: {self.passed}")

        print(f"Failed: {self.failed}")

        print(f"Skipped: {self.skipped}")

        print(
            "Final status: "
            + (
                "PASSED"
                if self.failed == 0
                else "FAILED"
            )
        )

        return 0 if self.failed == 0 else 1


def request_json(
    base_url,
    path,
    method="GET",
    payload=None,
):

    data = None

    headers = {
        "Accept": "application/json",
    }

    if payload is not None:

        data = json.dumps(payload).encode("utf-8")

        headers["Content-Type"] = "application/json"

    request = Request(
        base_url.rstrip("/") + path,
        data=data,
        headers=headers,
        method=method,
    )

    try:

        with urlopen(
            request,
            timeout=30,
        ) as response:

            body = json.loads(
                response.read().decode("utf-8")
            )

            return (
                response.status,
                body,
                response.headers,
            )

    except HTTPError as exc:

        raw = exc.read().decode("utf-8")

        try:

            body = json.loads(raw)

        except json.JSONDecodeError:

            body = {"detail": raw}

        return (
            exc.code,
            body,
            exc.headers,
        )


def valid_uuid(value):

    try:

        UUID(str(value))

        return True

    except (ValueError, TypeError, AttributeError):

        return False


def verify_safety(
    verification,
    payload,
    prefix,
):

    for name, expected in SAFETY_FLAGS.items():

        actual = payload.get(name)

        if isinstance(expected, bool):

            valid = actual is expected

        else:

            valid = actual == expected

        verification.check(
            f"{prefix}: {name}",
            valid,
        )


def verify_openapi(
    verification,
    base_url,
):

    print("\nOPENAPI VERIFICATION")

    status, body, _ = request_json(
        base_url,
        "/openapi.json",
    )

    verification.check(
        "OpenAPI schema available",
        status == 200,
    )

    paths = body.get("paths", {})

    expected = {
        "/recovery/execution/health": "get",
        "/recovery/executions": "get",
        "/recovery/executions/{payment_id}": "get",
        (
            "/recovery/executions/"
            "{payment_id}/eligibility"
        ): "get",
        "/recovery/execution/simulate": "post",
    }

    for path, method in expected.items():

        full_path = API_PREFIX + path

        operation = paths.get(
            full_path,
            {},
        ).get(method)

        verification.check(
            f"Endpoint registered: {method.upper()} {path}",
            operation is not None,
        )

        verification.check(
            f"Swagger tag: {path}",
            isinstance(operation, dict)
            and "Recovery Execution"
            in operation.get("tags", []),
        )

    schemas = body.get(
        "components",
        {},
    ).get("schemas", {})

    for schema in (
        "RecoveryExecutionResult",
        "RecoveryExecutionHealthResponse",
        "RecoveryExecutionListResponse",
        "RecoveryExecutionSimulationBody",
        "ExecutionEligibilityResult",
    ):

        verification.check(
            f"OpenAPI schema registered: {schema}",
            schema in schemas,
        )


def verify_health(
    verification,
    base_url,
):

    print("\nHEALTH VERIFICATION")

    status, body, headers = request_json(
        base_url,
        API_PREFIX + "/recovery/execution/health",
    )

    verification.check(
        "Health endpoint responds successfully",
        status == 200,
    )

    verification.check(
        "Recovery execution subsystem healthy",
        body.get("status") == "healthy",
    )

    verification.check(
        "PostgreSQL available",
        body.get("database_available") is True,
    )

    verification.check(
        "Redis available",
        body.get("redis_available") is True,
    )

    verification.check(
        "RabbitMQ available",
        body.get("rabbitmq_available") is True,
    )

    verification.check(
        "Execution queue available",
        body.get("execution_queue_available") is True,
    )

    verification.check(
        "Execution worker connected",
        body.get(
            "execution_queue_consumers",
            0,
        ) >= 1,
    )

    verification.check(
        "Simulation-only execution mode",
        body.get("execution_mode") == "SIMULATION_ONLY",
    )

    verification.check(
        "Execution remains unauthorized",
        body.get("execution_authorized") is False,
    )

    verification.check(
        "Deployment remains unapproved",
        body.get("deployment_status") == "NOT_APPROVED",
    )

    verification.check(
        "Health response caching disabled",
        headers.get("Cache-Control") == "no-store",
    )

    print(
        json.dumps(
            body,
            indent=2,
        )
    )


def verify_detail(
    verification,
    base_url,
    payment_id,
):

    print("\nEXECUTION DETAIL VERIFICATION")

    path = (
        API_PREFIX
        + "/recovery/executions/"
        + payment_id
    )

    status, body, headers = request_json(
        base_url,
        path,
    )

    verification.check(
        "Execution detail endpoint available",
        status == 200,
    )

    verification.check(
        "Correct payment identity",
        body.get("payment_id") == payment_id,
    )

    verification.check(
        "Valid execution identifier",
        valid_uuid(body.get("execution_id")),
    )

    verification.check(
        "Valid decision identifier",
        valid_uuid(body.get("decision_id")),
    )

    verification.check(
        "Permanent execution source",
        body.get("execution_source") == "DATABASE",
    )

    verification.check(
        "Terminal execution stopped",
        body.get("execution_status") == "STOPPED",
    )

    verification.check(
        "Terminal recovery action",
        body.get("effective_action") == "STOP_RETRY",
    )

    verification.check(
        "No outstanding payment balance",
        body.get("outstanding_amount_paise") == 0,
    )

    verification.check(
        "No payment link",
        "payment_link" in body
        and body["payment_link"] is None,
    )

    verification.check(
        "No scheduled payment execution",
        "earliest_execution_at" in body
        and body["earliest_execution_at"] is None,
    )

    verification.check(
        "Detail response caching disabled",
        headers.get("Cache-Control") == "no-store",
    )

    verify_safety(
        verification,
        body,
        "Permanent execution",
    )

    second_status, second_body, _ = request_json(
        base_url,
        path,
    )

    verification.check(
        "Repeated detail retrieval succeeds",
        second_status == 200,
    )

    verification.check(
        "Repeated retrieval preserves execution",
        second_body == body,
    )

    return body


def verify_list(
    verification,
    base_url,
    payment_id,
):

    print("\nEXECUTION LIST VERIFICATION")

    path = (
        API_PREFIX
        + "/recovery/executions"
    )

    status, body, headers = request_json(
        base_url,
        path + "?limit=20&offset=0",
    )

    verification.check(
        "Execution list available",
        status == 200,
    )

    items = body.get("items", [])

    verification.check(
        "Execution list is an array",
        isinstance(items, list),
    )

    verification.check(
        "Execution records exist",
        body.get("total", 0) >= 1,
    )

    verification.check(
        "List limit preserved",
        body.get("limit") == 20,
    )

    verification.check(
        "List offset preserved",
        body.get("offset") == 0,
    )

    verification.check(
        "List respects requested limit",
        len(items) <= 20,
    )

    verification.check(
        "List response caching disabled",
        headers.get("Cache-Control") == "no-store",
    )

    status, filtered, _ = request_json(
        base_url,
        path + "?execution_status=STOPPED&limit=100",
    )

    verification.check(
        "Stopped execution filter available",
        status == 200,
    )

    filtered_items = filtered.get("items", [])

    verification.check(
        "Stopped execution filter correct",
        bool(filtered_items)
        and all(
            item.get("execution_status") == "STOPPED"
            for item in filtered_items
        ),
    )

    verification.check(
        "Expected fixture in stopped executions",
        any(
            item.get("payment_id") == payment_id
            for item in filtered_items
        ),
    )

    status, limited, _ = request_json(
        base_url,
        path + "?limit=1",
    )

    verification.check(
        "Single-record pagination works",
        status == 200
        and len(limited.get("items", [])) == 1,
    )

    status, empty, _ = request_json(
        base_url,
        path + "?limit=1&offset=100000",
    )

    verification.check(
        "Empty pagination handled",
        status == 200
        and empty.get("items") == [],
    )


def verify_eligibility(
    verification,
    base_url,
    payment_id,
    execution,
):

    print("\nELIGIBILITY VERIFICATION")

    status, body, headers = request_json(
        base_url,
        API_PREFIX
        + "/recovery/executions/"
        + payment_id
        + "/eligibility",
    )

    verification.check(
        "Eligibility endpoint available",
        status == 200,
    )

    verification.check(
        "Eligibility payment identity",
        body.get("payment_id") == payment_id,
    )

    verification.check(
        "Eligibility decision identity",
        body.get("decision_id")
        == execution.get("decision_id"),
    )

    verification.check(
        "Stored eligibility matches execution",
        body == execution.get("eligibility"),
    )

    verification.check(
        "Eligibility does not authorize execution",
        body.get("execution_authorized") is False,
    )

    verification.check(
        "External execution disabled",
        body.get("external_execution_allowed") is False,
    )

    verification.check(
        "Gateway operations disabled",
        body.get("gateway_operation_allowed") is False,
    )

    verification.check(
        "Customer contact disabled",
        body.get("customer_contact_allowed") is False,
    )

    verification.check(
        "Eligibility response caching disabled",
        headers.get("Cache-Control") == "no-store",
    )


def simulation_payload():

    identifier = uuid4().hex

    return {
        "decision_id": str(uuid4()),
        "payment_id": f"pay_controlled_{identifier}",
        "order_id": f"order_controlled_{identifier}",
        "selected_action": "STOP_RETRY",
        "outstanding_amount_paise": 0,
        "currency": "INR",
        "simulation_only": True,
    }


def verify_simulation(
    verification,
    base_url,
):

    print("\nCONTROLLED SIMULATION VERIFICATION")

    path = (
        API_PREFIX
        + "/recovery/execution/simulate"
    )

    payload = simulation_payload()

    status, body, headers = request_json(
        base_url,
        path,
        method="POST",
        payload=payload,
    )

    verification.check(
        "Controlled stop simulation succeeds",
        status == 200,
    )

    verification.check(
        "Controlled simulation source",
        body.get("execution_source")
        == "CONTROLLED_SIMULATION",
    )

    verification.check(
        "Controlled payment identity preserved",
        body.get("payment_id")
        == payload["payment_id"],
    )

    verification.check(
        "Controlled decision identity preserved",
        body.get("decision_id")
        == payload["decision_id"],
    )

    verification.check(
        "Controlled stop action preserved",
        body.get("effective_action") == "STOP_RETRY",
    )

    verification.check(
        "Controlled stop execution stopped",
        body.get("execution_status") == "STOPPED",
    )

    verification.check(
        "Simulation response caching disabled",
        headers.get("Cache-Control") == "no-store",
    )

    verify_safety(
        verification,
        body,
        "Controlled stop",
    )

    status, _, _ = request_json(
        base_url,
        API_PREFIX
        + "/recovery/executions/"
        + payload["payment_id"],
    )

    verification.check(
        "Controlled simulation not persisted",
        status == 404,
    )

    retry_payload = simulation_payload()

    retry_payload.update({
        "selected_action": "IMMEDIATE_RETRY",
        "outstanding_amount_paise": 50000,
    })

    status, retry, _ = request_json(
        base_url,
        path,
        method="POST",
        payload=retry_payload,
    )

    verification.check(
        "Controlled retry simulation succeeds",
        status == 200,
    )

    verification.check(
        "Controlled retry source",
        retry.get("execution_source")
        == "CONTROLLED_SIMULATION",
    )

    verification.check(
        "Controlled retry remains simulated",
        retry.get("execution_status") == "SIMULATED",
    )

    verify_safety(
        verification,
        retry,
        "Controlled retry",
    )

    status, _, _ = request_json(
        base_url,
        API_PREFIX
        + "/recovery/executions/"
        + retry_payload["payment_id"],
    )

    verification.check(
        "Controlled retry not persisted",
        status == 404,
    )


def verify_invalid_requests(
    verification,
    base_url,
):

    print("\nINVALID REQUEST VERIFICATION")

    list_path = (
        API_PREFIX
        + "/recovery/executions"
    )

    for query in (
        "?limit=0",
        "?limit=101",
        "?offset=-1",
        "?execution_status=INVALID",
    ):

        status, _, _ = request_json(
            base_url,
            list_path + query,
        )

        verification.check(
            f"Invalid pagination/filter rejected: {query}",
            status == 422,
        )

    status, _, _ = request_json(
        base_url,
        list_path + "/invalid-payment",
    )

    verification.check(
        "Invalid payment identifier rejected",
        status == 422,
    )

    missing_id = f"pay_missing_{uuid4().hex}"

    status, _, _ = request_json(
        base_url,
        list_path + "/" + missing_id,
    )

    verification.check(
        "Unknown execution returns 404",
        status == 404,
    )

    status, _, _ = request_json(
        base_url,
        list_path
        + "/"
        + missing_id
        + "/eligibility",
    )

    verification.check(
        "Unknown eligibility returns 404",
        status == 404,
    )

    path = (
        API_PREFIX
        + "/recovery/execution/simulate"
    )

    invalid_cases = {
        "Live execution request": {
            "simulation_only": False,
        },
        "Real payment identifier": {
            "payment_id": DEFAULT_PAYMENT_ID,
        },
        "Real order identifier": {
            "order_id": "order_real123",
        },
        "Invalid decision identifier": {
            "decision_id": "invalid",
        },
        "Unsupported action": {
            "selected_action": "INVALID_ACTION",
        },
        "Negative outstanding amount": {
            "outstanding_amount_paise": -1,
        },
        "Excessive outstanding amount": {
            "outstanding_amount_paise": 10000001,
        },
        "Invalid stop balance": {
            "outstanding_amount_paise": 500,
        },
        "Invalid retry balance": {
            "selected_action": "IMMEDIATE_RETRY",
            "outstanding_amount_paise": 0,
        },
        "Unsupported currency": {
            "currency": "USD",
        },
        "Negative execution delay": {
            "minimum_delay_minutes": -1,
        },
        "Excessive execution delay": {
            "minimum_delay_minutes": 1441,
        },
        "Unauthorized execution flag": {
            "execution_authorized": True,
        },
        "Unauthorized gateway flag": {
            "gateway_called": True,
        },
        "Non-integer amount": {
            "outstanding_amount_paise": "500",
        },
    }

    for name, changes in invalid_cases.items():

        payload = simulation_payload()

        payload.update(changes)

        status, _, _ = request_json(
            base_url,
            path,
            method="POST",
            payload=payload,
        )

        verification.check(
            f"{name} rejected",
            status == 422,
        )


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
    )

    parser.add_argument(
        "--payment-id",
        default=DEFAULT_PAYMENT_ID,
    )

    parser.add_argument(
        "--mode",
        choices=[
            "configuration",
            "all",
        ],
        default="all",
    )

    args = parser.parse_args()

    verification = Verification()

    try:

        verify_openapi(
            verification,
            args.base_url,
        )

        if args.mode == "all":

            verify_health(
                verification,
                args.base_url,
            )

            execution = verify_detail(
                verification,
                args.base_url,
                args.payment_id,
            )

            verify_list(
                verification,
                args.base_url,
                args.payment_id,
            )

            verify_eligibility(
                verification,
                args.base_url,
                args.payment_id,
                execution,
            )

            verify_simulation(
                verification,
                args.base_url,
            )

            verify_invalid_requests(
                verification,
                args.base_url,
            )

            status, final_execution, _ = request_json(
                args.base_url,
                API_PREFIX
                + "/recovery/executions/"
                + args.payment_id,
            )

            verification.check(
                "Permanent execution remains available",
                status == 200,
            )

            verification.check(
                "Permanent execution unchanged after simulations",
                final_execution == execution,
            )

    except Exception as exc:

        verification.check(
            f"Verification completed without exception: "
            f"{type(exc).__name__}: {exc}",
            False,
        )

    return verification.summary()


if __name__ == "__main__":

    sys.exit(main())