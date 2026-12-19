"""Verify integrated recovery execution and safety boundaries."""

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

API_PREFIX = "/api/v1/recovery"

EXECUTION_SAFETY_FLAGS = {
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


class VerificationReport:

    def __init__(self):

        self.passed = 0
        self.failed = 0

    def check(self, name, condition):

        if condition:

            self.passed += 1
            print(f"[PASSED] {name}")

        else:

            self.failed += 1
            print(f"[FAILED] {name}")

    def require(self, name, condition):

        self.check(name, condition)

        if not condition:

            raise RuntimeError(
                f"Required check failed: {name}"
            )

    def summary(self):

        total = self.passed + self.failed

        success = (
            total > 0
            and self.failed == 0
        )

        print("\n" + "=" * 70)
        print("RECOVERY EXECUTION INTEGRATION SUMMARY")
        print("=" * 70)

        print("Total checks:", total)
        print("Passed:", self.passed)
        print("Failed:", self.failed)
        print("Skipped: 0")

        print(
            "Final status:",
            "PASSED" if success else "FAILED",
        )

        return 0 if success else 1


def request_json(
    base_url,
    path,
    method="GET",
    payload=None,
):

    body = None

    headers = {
        "Accept": "application/json",
    }

    if payload is not None:

        body = json.dumps(
            payload,
            allow_nan=False,
        ).encode("utf-8")

        headers["Content-Type"] = "application/json"

    request = Request(
        url=base_url.rstrip("/") + path,
        data=body,
        headers=headers,
        method=method,
    )

    try:

        with urlopen(
            request,
            timeout=30,
        ) as response:

            return (
                response.status,
                json.loads(
                    response.read().decode("utf-8")
                ),
            )

    except HTTPError as error:

        raw = error.read().decode(
            "utf-8",
            errors="replace",
        )

        try:

            result = json.loads(raw)

        except json.JSONDecodeError:

            result = {
                "detail": raw,
            }

        return error.code, result


def valid_uuid(value):

    try:

        UUID(str(value))

        return True

    except (ValueError, TypeError, AttributeError):

        return False


def verify_safety(
    report,
    payload,
    prefix,
):

    for field, expected in EXECUTION_SAFETY_FLAGS.items():

        actual = payload.get(field)

        valid = (
            actual is expected
            if isinstance(expected, bool)
            else actual == expected
        )

        report.check(
            f"{prefix}: {field}",
            valid,
        )


def verify_openapi(report, base_url):

    print("\nOPENAPI INTEGRATION")

    status, schema = request_json(
        base_url,
        "/openapi.json",
    )

    report.require(
        "OpenAPI available",
        status == 200,
    )

    expected_routes = {
        f"{API_PREFIX}/health": "get",
        f"{API_PREFIX}/decisions": "get",
        f"{API_PREFIX}/{{payment_id}}": "get",
        f"{API_PREFIX}/{{payment_id}}/explanation": "get",
        f"{API_PREFIX}/execution/health": "get",
        f"{API_PREFIX}/executions": "get",
        f"{API_PREFIX}/executions/{{payment_id}}": "get",
        (
            f"{API_PREFIX}/executions/"
            "{payment_id}/eligibility"
        ): "get",
        f"{API_PREFIX}/execution/simulate": "post",
    }

    paths = schema.get("paths", {})

    for path, method in expected_routes.items():

        report.check(
            f"Integrated route: {method.upper()} {path}",
            method in paths.get(path, {}),
        )

    actual_recovery_paths = {
        path
        for path in paths
        if path.startswith(API_PREFIX + "/")
    }

    report.check(
        "All nine recovery API paths registered",
        actual_recovery_paths == set(expected_routes),
    )


def verify_infrastructure(report, base_url):

    print("\nINFRASTRUCTURE INTEGRATION")

    status, decision_health = request_json(
        base_url,
        f"{API_PREFIX}/health",
    )

    report.require(
        "Recovery decision health available",
        status == 200,
    )

    report.check(
        "Recovery decision infrastructure healthy",
        decision_health.get("status") == "healthy",
    )

    report.check(
        "Decision PostgreSQL connection available",
        decision_health.get("database_status") == "connected",
    )

    report.check(
        "Decision Redis connection available",
        decision_health.get("redis_status") == "connected",
    )

    report.check(
        "Decision RabbitMQ connection available",
        decision_health.get("rabbitmq_status") == "connected",
    )

    report.check(
        "Decision queue available",
        decision_health.get("recovery_queue_available") is True,
    )

    report.check(
        "Decision worker consuming",
        (decision_health.get("recovery_worker_consumers") or 0) >= 1,
    )

    status, execution_health = request_json(
        base_url,
        f"{API_PREFIX}/execution/health",
    )

    report.require(
        "Recovery execution health available",
        status == 200,
    )

    report.check(
        "Recovery execution infrastructure healthy",
        execution_health.get("status") == "healthy",
    )

    for field in (
        "database_available",
        "redis_available",
        "rabbitmq_available",
        "execution_queue_available",
    ):

        report.check(
            f"Execution infrastructure: {field}",
            execution_health.get(field) is True,
        )

    report.check(
        "Execution worker consuming",
        (execution_health.get("execution_queue_consumers") or 0) >= 1,
    )

    report.check(
        "Execution health simulation mode",
        execution_health.get("execution_mode") == "SIMULATION_ONLY",
    )

    report.check(
        "Execution health authorization disabled",
        execution_health.get("execution_authorized") is False,
    )

    report.check(
        "Execution health deployment not approved",
        execution_health.get("deployment_status") == "NOT_APPROVED",
    )


def verify_stored_pipeline(
    report,
    base_url,
    payment_id,
):

    print("\nSTORED PAYMENT RECOVERY PIPELINE")

    status, decision = request_json(
        base_url,
        f"{API_PREFIX}/{payment_id}",
    )

    report.require(
        "Stored recovery decision available",
        status == 200,
    )

    status, execution = request_json(
        base_url,
        f"{API_PREFIX}/executions/{payment_id}",
    )

    report.require(
        "Stored recovery execution available",
        status == 200,
    )

    status, eligibility = request_json(
        base_url,
        f"{API_PREFIX}/executions/{payment_id}/eligibility",
    )

    report.require(
        "Stored execution eligibility available",
        status == 200,
    )

    report.check(
        "Decision UUID valid",
        valid_uuid(decision.get("decision_id")),
    )

    report.check(
        "Execution UUID valid",
        valid_uuid(execution.get("execution_id")),
    )

    report.check(
        "Prediction UUID available",
        valid_uuid(decision.get("prediction_id")),
    )

    report.check(
        "Decision payment identity preserved",
        decision.get("payment_id") == payment_id,
    )

    report.check(
        "Execution payment identity preserved",
        execution.get("payment_id") == payment_id,
    )

    report.check(
        "Eligibility payment identity preserved",
        eligibility.get("payment_id") == payment_id,
    )

    report.check(
        "Decision and execution linked",
        execution.get("decision_id")
        == decision.get("decision_id"),
    )

    report.check(
        "Decision and eligibility linked",
        eligibility.get("decision_id")
        == decision.get("decision_id"),
    )

    report.check(
        "Order identity preserved",
        execution.get("order_id")
        == decision.get("order_id"),
    )

    report.check(
        "Execution eligibility matches stored snapshot",
        execution.get("eligibility") == eligibility,
    )

    report.check(
        "Selected recovery action preserved",
        execution.get("selected_action")
        == decision.get("selected_action"),
    )

    report.check(
        "Terminal recovery decision",
        decision.get("decision_status") == "STOP_RETRY",
    )

    report.check(
        "Terminal execution status",
        execution.get("execution_status") == "STOPPED",
    )

    report.check(
        "Effective action prevents retry",
        execution.get("effective_action") == "STOP_RETRY",
    )

    report.check(
        "Decision outstanding amount zero",
        decision.get("outstanding_amount_paise") == 0,
    )

    report.check(
        "Execution outstanding amount zero",
        execution.get("outstanding_amount_paise") == 0,
    )

    report.check(
        "Currency preserved",
        execution.get("currency")
        == decision.get("currency")
        == "INR",
    )

    report.check(
        "Execution retrieved from database",
        execution.get("execution_source") == "DATABASE",
    )

    report.check(
        "Execution remains simulation only",
        execution.get("execution_mode") == "SIMULATION_ONLY",
    )

    report.check(
        "No payment link created",
        execution.get("payment_link") is None,
    )

    report.check(
        "No execution scheduled",
        execution.get("earliest_execution_at") is None,
    )

    report.check(
        "No retry delay scheduled",
        execution.get("minimum_delay_minutes") == 0,
    )

    report.check(
        "Execution block reasons available",
        bool(execution.get("block_reasons")),
    )

    for field in (
        "execution_authorized",
        "external_execution_allowed",
        "gateway_operation_allowed",
        "customer_contact_allowed",
        "automatic_payment_retry_allowed",
        "learning_allowed",
        "feedback_expected",
    ):

        report.check(
            f"Eligibility restriction: {field}",
            eligibility.get(field) is False,
        )

    verify_safety(
        report,
        execution,
        "Stored execution safety",
    )

    print("\nINTEGRATED PAYMENT RECORD")

    print(
        json.dumps(
            {
                "payment_id": payment_id,
                "order_id": decision.get("order_id"),
                "prediction_id": decision.get("prediction_id"),
                "decision_id": decision.get("decision_id"),
                "execution_id": execution.get("execution_id"),
                "decision_status": decision.get("decision_status"),
                "execution_status": execution.get("execution_status"),
                "effective_action": execution.get("effective_action"),
                "outstanding_amount_paise": execution.get(
                    "outstanding_amount_paise"
                ),
                "execution_mode": execution.get("execution_mode"),
                "deployment_status": execution.get("deployment_status"),
            },
            indent=4,
            allow_nan=False,
        )
    )

    return decision, execution


def verify_execution_listing(
    report,
    base_url,
):

    print("\nEXECUTION LISTING INTEGRATION")

    status, listing = request_json(
        base_url,
        f"{API_PREFIX}/executions?limit=1&offset=0",
    )

    report.require(
        "Execution listing available",
        status == 200,
    )

    report.check(
        "Stored execution count available",
        listing.get("total", 0) >= 1,
    )

    report.check(
        "Execution pagination limit enforced",
        len(listing.get("items", [])) == 1,
    )

    report.check(
        "Execution pagination limit preserved",
        listing.get("limit") == 1,
    )

    report.check(
        "Execution pagination offset preserved",
        listing.get("offset") == 0,
    )

    return listing["total"]


def verify_controlled_simulation(
    report,
    base_url,
):

    print("\nCONTROLLED SIMULATION INTEGRATION")

    identifier = uuid4().hex

    payment_id = f"pay_controlled_{identifier}"

    payload = {
        "decision_id": str(uuid4()),
        "payment_id": payment_id,
        "order_id": f"order_controlled_{identifier}",
        "selected_action": "STOP_RETRY",
        "outstanding_amount_paise": 0,
        "currency": "INR",
        "simulation_only": True,
    }

    status, result = request_json(
        base_url,
        f"{API_PREFIX}/execution/simulate",
        method="POST",
        payload=payload,
    )

    report.require(
        "Controlled simulation accepted",
        status == 200,
    )

    report.check(
        "Controlled simulation source",
        result.get("execution_source") == "CONTROLLED_SIMULATION",
    )

    report.check(
        "Controlled payment identity preserved",
        result.get("payment_id") == payment_id,
    )

    report.check(
        "Controlled decision identity preserved",
        result.get("decision_id") == payload["decision_id"],
    )

    report.check(
        "Controlled execution stopped safely",
        result.get("execution_status") == "STOPPED",
    )

    report.check(
        "Controlled simulation does not create payment link",
        result.get("payment_link") is None,
    )

    verify_safety(
        report,
        result,
        "Controlled simulation safety",
    )

    status, _ = request_json(
        base_url,
        f"{API_PREFIX}/executions/{payment_id}",
    )

    report.check(
        "Controlled simulation not persisted",
        status == 404,
    )

    unsafe_payload = dict(payload)

    unsafe_payload["simulation_only"] = False

    status, _ = request_json(
        base_url,
        f"{API_PREFIX}/execution/simulate",
        method="POST",
        payload=unsafe_payload,
    )

    report.check(
        "Live execution request rejected",
        status == 422,
    )


def verify_preservation(
    report,
    base_url,
    payment_id,
    original_decision,
    original_execution,
    original_total,
):

    print("\nDATA PRESERVATION AND SAFETY")

    status, decision = request_json(
        base_url,
        f"{API_PREFIX}/{payment_id}",
    )

    report.require(
        "Original decision remains available",
        status == 200,
    )

    original = dict(original_decision)
    current = dict(decision)

    # Retrieval source may change between database and Redis.

    original.pop("source", None)
    current.pop("source", None)

    report.check(
        "Original decision content unchanged",
        original == current,
    )

    status, execution = request_json(
        base_url,
        f"{API_PREFIX}/executions/{payment_id}",
    )

    report.require(
        "Original execution remains available",
        status == 200,
    )

    report.check(
        "Original execution content unchanged",
        execution == original_execution,
    )

    status, listing = request_json(
        base_url,
        f"{API_PREFIX}/executions?limit=1&offset=0",
    )

    report.require(
        "Final execution listing available",
        status == 200,
    )

    report.check(
        "Stored execution count unchanged",
        listing.get("total") == original_total,
    )

    report.check(
        "No live execution authorized",
        execution.get("execution_authorized") is False,
    )

    report.check(
        "No external execution performed",
        execution.get("execution_performed") is False,
    )

    report.check(
        "No gateway operation performed",
        execution.get("gateway_called") is False,
    )

    report.check(
        "No customer contacted",
        execution.get("customer_contacted") is False,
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

    args = parser.parse_args()

    report = VerificationReport()

    try:

        verify_openapi(
            report,
            args.base_url,
        )

        verify_infrastructure(
            report,
            args.base_url,
        )

        decision, execution = verify_stored_pipeline(
            report,
            args.base_url,
            args.payment_id,
        )

        original_total = verify_execution_listing(
            report,
            args.base_url,
        )

        verify_controlled_simulation(
            report,
            args.base_url,
        )

        verify_preservation(
            report,
            args.base_url,
            args.payment_id,
            decision,
            execution,
            original_total,
        )

    except Exception as error:

        print(
            f"Verification error: "
            f"{type(error).__name__}: {error}"
        )

        report.check(
            "Integration verification completed",
            False,
        )

    return report.summary()


if __name__ == "__main__":

    sys.exit(main())