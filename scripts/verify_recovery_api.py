"""Verify recovery API configuration and stored responses."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import asyncio
import json
import sys

from typing import get_args
from unittest.mock import AsyncMock, patch
from uuid import UUID

from pydantic import ValidationError

from app.main import app

from app.api.routes.recovery import (
    RecoveryActionFilter,
    require_development_access,
)

from app.core.exceptions import (
    ResourceNotFoundError,
)

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.cache.redis_client import (
    close_redis_connection,
)

from app.repositories.recovery_decision_repository import (
    RecoveryDecisionRepository,
    RECOVERY_ACTIONS,
    SAFETY_FLAGS,
)

from app.schemas.recovery_query import (
    StoredRecoveryDecisionResponse,
)

from app.services.recovery_query_service import (
    recovery_query_service,
    get_recovery_health,
)


DEFAULT_PAYMENT_ID = verification_payment_id()

API_PREFIX = "/api/v1/recovery"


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

        print(
            "RECOVERY API VERIFICATION SUMMARY"
        )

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


def verify_safety(report, payload, prefix):

    for field, expected in SAFETY_FLAGS.items():

        value = payload.get(field)

        valid = (
            value is expected
            if isinstance(expected, bool)
            else value == expected
        )

        report.check(
            f"{prefix}: {field}",
            valid,
        )


def verify_configuration(report):

    schema = app.openapi()

    expected_paths = {
        f"{API_PREFIX}/health",
        f"{API_PREFIX}/decisions",
        f"{API_PREFIX}/{{payment_id}}",
        f"{API_PREFIX}/{{payment_id}}/explanation",
    }

    execution_paths = {
        f"{API_PREFIX}/execution/health",
        f"{API_PREFIX}/executions",
        f"{API_PREFIX}/executions/{{payment_id}}",
        f"{API_PREFIX}/executions/{{payment_id}}/eligibility",
        f"{API_PREFIX}/execution/simulate",
    }

    actual_paths = {
        path
        for path in schema["paths"]
        if path.startswith(API_PREFIX + "/")
        and path not in execution_paths
    }

    report.check(
        "Exactly four recovery decision API paths",
        actual_paths == expected_paths,
    )

    for path in sorted(expected_paths):

        report.require(
            f"Route registered: {path}",
            path in schema["paths"],
        )

        report.check(
            f"Read-only route: {path}",
            set(schema["paths"][path]) == {"get"},
        )

        report.check(
            f"Response schema available: {path}",
            "200" in schema["paths"][path]["get"]["responses"],
        )

    report.check(
        "Recovery action filters match repository",
        set(get_args(RecoveryActionFilter))
        == RECOVERY_ACTIONS,
    )

    list_parameters = schema["paths"][
        f"{API_PREFIX}/decisions"
    ]["get"]["parameters"]

    parameter_names = {
        parameter["name"]
        for parameter in list_parameters
    }

    report.check(
        "Decision status filter available",
        "decision_status" in parameter_names,
    )

    report.check(
        "Selected action filter available",
        "selected_action" in parameter_names,
    )

    report.check(
        "Pagination limit available",
        "limit" in parameter_names,
    )

    report.check(
        "Pagination offset available",
        "offset" in parameter_names,
    )

    report.check(
        "Development access guard available",
        callable(require_development_access),
    )

    for module in (
        "app.ml.runtime",
        "app.recovery.runtime",
        "xgboost",
        "shap",
    ):

        report.check(
            f"Protected runtime not imported: {module}",
            module not in sys.modules,
        )


async def verify_health(report):

    health = await get_recovery_health()

    payload = health.model_dump(
        mode="json"
    )

    report.check(
        "Recovery infrastructure healthy",
        health.status == "healthy",
    )

    report.check(
        "PostgreSQL connected",
        health.database_status == "connected",
    )

    report.check(
        "Redis connected",
        health.redis_status == "connected",
    )

    report.check(
        "RabbitMQ connected",
        health.rabbitmq_status == "connected",
    )

    report.check(
        "Recovery queue available",
        health.recovery_queue_available is True,
    )

    report.check(
        "Recovery queue identity",
        health.recovery_queue == "recovery.decision",
    )

    report.check(
        "Recovery worker available",
        health.recovery_worker_consumers is not None
        and health.recovery_worker_consumers >= 1,
    )

    report.check(
        "Stored decision count available",
        health.stored_decisions is not None
        and health.stored_decisions >= 1,
    )

    report.check(
        "Recovery runtime not falsely verified",
        health.recovery_runtime_status
        == "NOT_VERIFIED",
    )

    report.check(
        "Recovery execution environment",
        health.recovery_execution_environment
        == "Linux",
    )

    report.check(
        "API recovery artifacts not loaded",
        health.api_recovery_artifacts_loaded is False,
    )

    verify_safety(
        report,
        payload,
        "Health safety",
    )

    print("\nRECOVERY HEALTH")

    print(
        json.dumps(
            payload,
            indent=4,
            allow_nan=False,
        )
    )


async def verify_decisions(
    report,
    payment_id,
):

    async with AsyncSessionLocal() as session:

        repository = RecoveryDecisionRepository(
            session
        )

        original_count = (
            await repository.count_decisions()
        )

        original = await repository.get_payload(
            payment_id=payment_id,
        )

    report.require(
        "Existing recovery decision available",
        original is not None,
    )

    decision = await recovery_query_service.get_decision(
        payment_id=payment_id,
    )

    payload = decision.model_dump(
        mode="json"
    )

    report.check(
        "Decision UUID valid",
        isinstance(
            decision.decision_id,
            UUID,
        ),
    )

    report.check(
        "Decision identity preserved",
        str(decision.decision_id)
        == original["decision_id"],
    )

    report.check(
        "Payment identity preserved",
        decision.payment_id == payment_id,
    )

    report.check(
        "Database decision source",
        decision.decision_source == "DATABASE",
    )

    report.check(
        "Valid retrieval source",
        decision.source in {
            "database",
            "redis",
        },
    )

    report.check(
        "Known payment amount correct",
        decision.payment_amount_paise == 50000,
    )

    report.check(
        "Known outstanding amount zero",
        decision.outstanding_amount_paise == 0,
    )

    report.check(
        "Known terminal decision",
        decision.decision_status == "STOP_RETRY",
    )

    report.check(
        "Known terminal eligibility",
        decision.eligibility_status == "TERMINAL",
    )

    report.check(
        "Known selected action",
        decision.selected_action == "STOP_RETRY",
    )

    report.check(
        "Decision timestamps valid",
        decision.updated_at >= decision.created_at,
    )

    report.check(
        "No policy scores for terminal decision",
        decision.action_scores == [],
    )

    report.check(
        "No sampled probability for terminal decision",
        decision.sampled_probability is None,
    )

    report.check(
        "No posterior mean for terminal decision",
        decision.posterior_mean is None,
    )

    verify_safety(
        report,
        payload,
        "Decision safety",
    )

    explanation = (
        await recovery_query_service.get_explanation(
            payment_id=payment_id,
        )
    )

    report.check(
        "Explanation decision identity",
        explanation.decision_id
        == decision.decision_id,
    )

    report.check(
        "Explanation payment identity",
        explanation.payment_id == payment_id,
    )

    report.check(
        "Explanation action matches decision",
        explanation.selected_action
        == decision.selected_action,
    )

    report.check(
        "Explanation content preserved",
        explanation.explanation
        == decision.explanation,
    )

    report.check(
        "Explanation block reasons available",
        bool(
            explanation.explanation.block_reasons
        ),
    )

    report.check(
        "Paid order reason available",
        "ORDER_ALREADY_PAID"
        in explanation.explanation.block_reasons,
    )

    verify_safety(
        report,
        explanation.model_dump(mode="json"),
        "Explanation safety",
    )

    listing = (
        await recovery_query_service.list_decisions()
    )

    report.check(
        "Decision listing source",
        listing.source == "database",
    )

    report.check(
        "Decision listing count",
        listing.pagination.count
        == len(listing.items),
    )

    report.check(
        "Decision listing total",
        listing.pagination.total
        == original_count,
    )

    report.check(
        "Default pagination limit",
        listing.pagination.limit == 20,
    )

    report.check(
        "Default pagination offset",
        listing.pagination.offset == 0,
    )

    filtered = (
        await recovery_query_service.list_decisions(
            decision_status="STOP_RETRY",
            selected_action="STOP_RETRY",
        )
    )

    report.check(
        "Filtered terminal decisions available",
        filtered.pagination.total >= 1,
    )

    report.check(
        "Decision status filtering",
        all(
            item.decision_status == "STOP_RETRY"
            for item in filtered.items
        ),
    )

    report.check(
        "Selected action filtering",
        all(
            item.selected_action == "STOP_RETRY"
            for item in filtered.items
        ),
    )

    limited = (
        await recovery_query_service.list_decisions(
            limit=1,
        )
    )

    report.check(
        "Pagination limit enforced",
        len(limited.items) <= 1,
    )

    empty = (
        await recovery_query_service.list_decisions(
            offset=original_count,
            limit=20,
        )
    )

    report.check(
        "Pagination beyond records returns empty list",
        empty.items == [],
    )

    report.check(
        "Empty page count correct",
        empty.pagination.count == 0,
    )

    report.check(
        "Empty page has no next page",
        empty.pagination.has_next is False,
    )

    report.check(
        "Empty page has previous records",
        empty.pagination.has_previous is True,
    )

    # Verify database fallback without stopping Redis.

    with patch(
        "app.services.recovery_decision_storage_service."
        "recovery_decision_cache.get_decision",
        new=AsyncMock(
            side_effect=ConnectionError(
                "Controlled cache failure"
            )
        ),
    ):

        fallback = (
            await recovery_query_service.get_decision(
                payment_id=payment_id,
            )
        )

        report.check(
            "Redis failure falls back to database",
            fallback.source == "database",
        )

        report.check(
            "Fallback preserves decision identity",
            fallback.decision_id
            == decision.decision_id,
        )

    cached = (
        await recovery_query_service.get_decision(
            payment_id=payment_id,
        )
    )

    report.check(
        "Validated Redis cache retrieval",
        cached.source == "redis",
    )

    report.check(
        "Cache preserves decision identity",
        cached.decision_id
        == decision.decision_id,
    )

    # Verify unsafe response values are rejected.

    for field, expected in SAFETY_FLAGS.items():

        invalid = dict(payload)

        invalid[field] = (
            not expected
            if isinstance(expected, bool)
            else "APPROVED"
        )

        try:

            StoredRecoveryDecisionResponse.model_validate(
                invalid
            )

        except ValidationError:

            report.check(
                f"Unsafe response rejected: {field}",
                True,
            )

        else:

            report.check(
                f"Unsafe response rejected: {field}",
                False,
            )

    try:

        await recovery_query_service.get_decision(
            payment_id="pay_nonexistent_verification",
        )

    except ResourceNotFoundError:

        report.check(
            "Missing decision rejected",
            True,
        )

    else:

        report.check(
            "Missing decision rejected",
            False,
        )

    async with AsyncSessionLocal() as session:

        repository = RecoveryDecisionRepository(
            session
        )

        final_count = (
            await repository.count_decisions()
        )

        final = await repository.get_payload(
            payment_id=payment_id,
        )

    report.check(
        "Read-only queries preserve database count",
        final_count == original_count,
    )

    report.check(
        "Read-only queries preserve original decision",
        final == original,
    )

    print("\nRECOVERY DECISION")

    print(
        json.dumps(
            payload,
            indent=4,
            allow_nan=False,
        )
    )

    print("\nRECOVERY EXPLANATION")

    print(
        explanation.model_dump_json(
            indent=4
        )
    )


async def verify_degraded_health(report):

    with patch(
        "app.services.recovery_query_service."
        "check_redis_connection",
        new=AsyncMock(return_value=False),
    ):

        result = await get_recovery_health()

        report.check(
            "Redis unavailable produces degraded health",
            result.status == "degraded",
        )

        report.check(
            "Redis unavailable reported correctly",
            result.redis_status == "unavailable",
        )

    with patch(
        "app.services.recovery_query_service."
        "check_database_connection",
        new=AsyncMock(return_value=False),
    ):

        result = await get_recovery_health()

        report.check(
            "Database unavailable produces unavailable health",
            result.status == "unavailable",
        )

        report.check(
            "Database unavailable reported correctly",
            result.database_status == "unavailable",
        )

        report.check(
            "Unavailable database count not fabricated",
            result.stored_decisions is None,
        )


async def run_verification(
    report,
    mode,
    payment_id,
):

    try:

        verify_configuration(report)

        if mode == "configuration":

            return

        await verify_health(report)

        await verify_decisions(
            report,
            payment_id,
        )

        await verify_degraded_health(report)

    finally:

        try:

            await close_redis_connection()

        finally:

            await close_database_connection()


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--mode",
        choices=[
            "configuration",
            "database",
        ],
        default="configuration",
    )

    parser.add_argument(
        "--payment-id",
        default=DEFAULT_PAYMENT_ID,
    )

    args = parser.parse_args()

    report = VerificationReport()

    try:

        asyncio.run(
            run_verification(
                report,
                args.mode,
                args.payment_id,
            )
        )

    except Exception as error:

        print(
            f"Verification error: "
            f"{type(error).__name__}: {error}"
        )

        report.check(
            "Verification execution",
            False,
        )

    return report.summary()


if __name__ == "__main__":

    sys.exit(main())