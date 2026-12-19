"""Verify recovery decision and execution analytics."""

import asyncio

from copy import deepcopy

from datetime import datetime, timedelta, timezone

from decimal import Decimal

from sqlalchemy import select

from app.db.models.recovery_decision import RecoveryDecision

from app.db.models.recovery_execution import RecoveryExecution

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.schemas.analytics import (
    AnalyticsRequest,
    AnalyticsDateRange,
)

from app.schemas.recovery_analytics import (
    RecoveryAnalyticsResponse,
)

from app.services.recovery_analytics_service import (
    recovery_analytics_service,
)


class Verification:

    def __init__(self):

        self.passed = 0

        self.failed = 0

    def check(self, description, condition):

        if condition:

            self.passed += 1

            print(f"[PASSED] {description}")

        else:

            self.failed += 1

            print(f"[FAILED] {description}")

    def rejects(self, description, operation):

        try:

            operation()

        except (ValueError, TypeError):

            self.check(description, True)

        else:

            self.check(description, False)

    def finish(self):

        print("\n" + "=" * 65)

        print("RECOVERY ANALYTICS VERIFICATION")

        print("=" * 65)

        print(
            f"Total checks  : "
            f"{self.passed + self.failed}"
        )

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


service = recovery_analytics_service


def controlled_data():

    decision = {

        "id": 1,

        "decision_source": "DATABASE",

        "decision_status": "BLOCKED",

        "eligibility_status": "INELIGIBLE",

        "selected_action": "MANUAL_REVIEW",

        "selection_method": "CONTROLLED_TEST",

        "latency_ms": 10.0,

        "simulation_only": True,

        "execution_authorized": False,

        "automatic_payment_retry_allowed": False,

        "learning_allowed": False,

        "feedback_expected": False,

        "manual_review_required": True,

        "deployment_status": "NOT_APPROVED",
    }

    second_decision = deepcopy(decision)

    second_decision.update({

        "id": 2,

        "selected_action": "STOP_RETRY",

        "latency_ms": 20.0,

        "manual_review_required": False,
    })

    third_decision = deepcopy(decision)

    third_decision.update({

        "id": 3,

        "selected_action": "DELAYED_RETRY",

        "latency_ms": 30.0,
    })

    execution = {

        "id": 101,

        "decision_id": 1,

        "execution_source": "DATABASE",

        "execution_status": "BLOCKED",

        "selected_action": "MANUAL_REVIEW",

        "effective_action": "MANUAL_REVIEW",

        "operation": "CONTROLLED_NO_OPERATION",

        "block_reasons": [

            "EXECUTION_NOT_AUTHORIZED",

            "DEPLOYMENT_NOT_APPROVED",
        ],

        "latency_ms": 5.0,

        "execution_mode": "SIMULATION_ONLY",

        "simulation_only": True,

        "execution_authorized": False,

        "execution_performed": False,

        "gateway_called": False,

        "customer_contacted": False,

        "payment_link_created": False,

        "automatic_payment_retry_allowed": False,

        "learning_allowed": False,

        "feedback_expected": False,

        "manual_review_required": True,

        "deployment_status": "NOT_APPROVED",
    }

    second_execution = deepcopy(execution)

    second_execution.update({

        "id": 102,

        "decision_id": 2,

        "execution_status": "STOPPED",

        "selected_action": "STOP_RETRY",

        "effective_action": "STOP_RETRY",

        "latency_ms": 10.0,

        "manual_review_required": False,

        "block_reasons": [

            "EXECUTION_NOT_AUTHORIZED",
        ],
    })

    third_execution = deepcopy(execution)

    third_execution.update({

        "id": 103,

        "decision_id": 3,

        "selected_action": "DELAYED_RETRY",

        "effective_action": "MANUAL_REVIEW",

        "latency_ms": 15.0,

        "block_reasons": [

            "EXECUTION_NOT_AUTHORIZED",

            "DEPLOYMENT_NOT_APPROVED",

            "DEPLOYMENT_NOT_APPROVED",
        ],
    })

    return {

        "decisions": [

            decision,

            second_decision,

            third_decision,
        ],

        "executions": [

            execution,

            second_execution,

            third_execution,
        ],
    }


def build(data):

    return service.build_response(

        request=AnalyticsRequest(),

        data=data,

        source="CONTROLLED_TEST",
    )


def verify_controlled(v):

    response = build(controlled_data())

    reasons = {

        item.category: item.count

        for item in response.blocking_reason_distribution.items
    }

    checks = (

        (
            "Controlled decision count",
            response.decisions.total_recovery_decisions == 3,
        ),

        (
            "Decision latency samples",
            response.decisions.latency_sample_count == 3,
        ),

        (
            "Average decision latency",
            response.decisions.average_decision_latency_ms
            == Decimal("20.00"),
        ),

        (
            "Controlled execution count",
            response.executions.total_recovery_executions == 3,
        ),

        (
            "Blocked executions",
            response.executions.blocked_executions == 2,
        ),

        (
            "Stopped executions",
            response.executions.stopped_executions == 1,
        ),

        (
            "Execution latency samples",
            response.execution_latency_sample_count == 3,
        ),

        (
            "Average execution latency",
            response.average_execution_latency_ms
            == Decimal("10.00"),
        ),

        (
            "Manual review decisions",
            response.manual_review_decisions == 2,
        ),

        (
            "Manual review executions",
            response.manual_review_executions == 2,
        ),

        (
            "Changed execution actions",
            response.changed_execution_actions == 1,
        ),

        (
            "Decision action distribution",
            response.decision_action_distribution.total == 3,
        ),

        (
            "Decision status distribution",
            response.decision_status_distribution.total == 3,
        ),

        (
            "Selection method distribution",
            response.selection_method_distribution.total == 3,
        ),

        (
            "Decision eligibility distribution",
            response.decision_eligibility_distribution.total == 3,
        ),

        (
            "Execution status distribution",
            response.execution_status_distribution.total == 3,
        ),

        (
            "Selected execution action distribution",
            response.execution_selected_action_distribution.total == 3,
        ),

        (
            "Effective execution action distribution",
            response.execution_effective_action_distribution.total == 3,
        ),

        (
            "Execution operation distribution",
            response.execution_operation_distribution.total == 3,
        ),

        (
            "Blocking reason occurrences",
            response.blocking_reason_distribution.total == 5,
        ),

        (
            "Unauthorized execution reasons",
            reasons["EXECUTION_NOT_AUTHORIZED"] == 3,
        ),

        (
            "Duplicate reasons counted once per execution",
            reasons["DEPLOYMENT_NOT_APPROVED"] == 2,
        ),

        (
            "Simulation-only decisions",
            response.safety.simulation_only_decisions == 3,
        ),

        (
            "Simulation-only executions",
            response.safety.simulation_only_executions == 3,
        ),

        (
            "No authorized decisions",
            response.safety.authorized_decisions == 0,
        ),

        (
            "No authorized executions",
            response.safety.authorized_executions == 0,
        ),

        (
            "No performed executions",
            response.safety.performed_executions == 0,
        ),

        (
            "No gateway calls",
            response.safety.gateway_calls == 0,
        ),

        (
            "No customer contacts",
            response.safety.customer_contacts == 0,
        ),

        (
            "No payment links",
            response.safety.payment_links_created == 0,
        ),

        (
            "Learning remains disabled",
            response.safety.learning_allowed is False,
        ),

        (
            "Deployment remains unapproved",
            response.safety.deployment_status == "NOT_APPROVED",
        ),

        (
            "Controlled source",
            response.metadata.source == "CONTROLLED_TEST",
        ),

        (
            "JSON round-trip",
            RecoveryAnalyticsResponse.model_validate_json(
                response.model_dump_json()
            ) == response,
        ),
    )

    for description, condition in checks:

        v.check(description, condition)


def verify_invalid(v):

    decision_cases = (

        ("simulation_only", False),

        ("execution_authorized", True),

        ("automatic_payment_retry_allowed", True),

        ("learning_allowed", True),

        ("feedback_expected", True),

        ("deployment_status", "APPROVED"),

        ("decision_source", "UNKNOWN"),

        ("latency_ms", -1),

        ("selected_action", ""),

        ("manual_review_required", 1),
    )

    execution_cases = (

        ("simulation_only", False),

        ("execution_authorized", True),

        ("execution_performed", True),

        ("gateway_called", True),

        ("customer_contacted", True),

        ("payment_link_created", True),

        ("automatic_payment_retry_allowed", True),

        ("learning_allowed", True),

        ("feedback_expected", True),

        ("deployment_status", "APPROVED"),

        ("execution_source", "UNKNOWN"),

        ("execution_status", "SUCCESS"),

        ("execution_mode", "LIVE"),

        ("effective_action", "IMMEDIATE_RETRY"),

        ("latency_ms", -1),

        ("block_reasons", []),

        ("block_reasons", [""]),

        ("block_reasons", "INVALID"),

        ("manual_review_required", 1),
    )

    for section, cases in (

        ("decisions", decision_cases),

        ("executions", execution_cases),
    ):

        for field, value in cases:

            data = controlled_data()

            data[section][0][field] = value

            v.rejects(

                f"Unsafe record rejected: "
                f"{section}.{field}={value}",

                lambda data=data: build(data),
            )

    for section in ("decisions", "executions"):

        data = controlled_data()

        data[section].append(

            deepcopy(data[section][0])
        )

        v.rejects(

            f"Duplicate {section} rejected",

            lambda data=data: build(data),
        )

    data = controlled_data()

    data["executions"][1]["decision_id"] = 1

    v.rejects(

        "Duplicate execution decision identity rejected",

        lambda: build(data),
    )


def verify_empty(v, response):

    checks = (

        (
            "Empty decision count",
            response.decisions.total_recovery_decisions == 0,
        ),

        (
            "Empty execution count",
            response.executions.total_recovery_executions == 0,
        ),

        (
            "Empty decision latency",
            response.decisions.average_decision_latency_ms is None,
        ),

        (
            "Empty execution latency",
            response.average_execution_latency_ms is None,
        ),

        (
            "Empty blocking reasons",
            response.blocking_reason_distribution.total == 0,
        ),

        (
            "Empty changed actions",
            response.changed_execution_actions == 0,
        ),

        (
            "Empty safety totals",
            response.safety.simulation_only_decisions == 0
            and response.safety.simulation_only_executions == 0,
        ),
    )

    for description, condition in checks:

        v.check(description, condition)


async def verify_database(v):

    request = AnalyticsRequest()

    response = await service.get_analytics(

        request=request
    )

    async with AsyncSessionLocal() as session:

        decision_result = await session.execute(

            select(RecoveryDecision).where(

                RecoveryDecision.currency
                == request.currency,

                RecoveryDecision.created_at
                >= request.date_range.start,

                RecoveryDecision.created_at
                < request.date_range.end,
            )
        )

        decisions = decision_result.scalars().all()

        execution_result = await session.execute(

            select(RecoveryExecution).where(

                RecoveryExecution.currency
                == request.currency,

                RecoveryExecution.created_at
                >= request.date_range.start,

                RecoveryExecution.created_at
                < request.date_range.end,
            )
        )

        executions = execution_result.scalars().all()

        decision_latencies = [

            Decimal(str(row.latency_ms))

            for row in decisions

            if row.latency_ms is not None
        ]

        execution_latencies = [

            Decimal(str(row.latency_ms))

            for row in executions

            if row.latency_ms is not None
        ]

        def average_matches(actual, values):

            if not values:

                return actual is None

            expected = sum(values) / len(values)

            return (

                actual is not None

                and abs(actual - expected)
                <= Decimal("0.005")
            )

        checks = (

            (
                "Database source",
                response.metadata.source == "DATABASE",
            ),

            (
                "Database decision count",
                response.decisions.total_recovery_decisions
                == len(decisions),
            ),

            (
                "Database execution count",
                response.executions.total_recovery_executions
                == len(executions),
            ),

            (
                "Database blocked executions",
                response.executions.blocked_executions
                == sum(
                    row.execution_status == "BLOCKED"
                    for row in executions
                ),
            ),

            (
                "Database stopped executions",
                response.executions.stopped_executions
                == sum(
                    row.execution_status == "STOPPED"
                    for row in executions
                ),
            ),

            (
                "Database average decision latency",
                average_matches(
                    response.decisions.average_decision_latency_ms,
                    decision_latencies,
                ),
            ),

            (
                "Database average execution latency",
                average_matches(
                    response.average_execution_latency_ms,
                    execution_latencies,
                ),
            ),

            (
                "Database manual review decisions",
                response.manual_review_decisions
                == sum(
                    row.manual_review_required
                    for row in decisions
                ),
            ),

            (
                "Database manual review executions",
                response.manual_review_executions
                == sum(
                    row.manual_review_required
                    for row in executions
                ),
            ),

            (
                "Database changed actions",
                response.changed_execution_actions
                == sum(
                    row.selected_action != row.effective_action
                    for row in executions
                ),
            ),

            (
                "Database blocking reason occurrences",
                response.blocking_reason_distribution.total
                == sum(
                    len(set(row.block_reasons))
                    for row in executions
                ),
            ),

            (
                "Database simulation-only decisions",
                all(
                    row.simulation_only is True
                    for row in decisions
                ),
            ),

            (
                "Database simulation-only executions",
                all(
                    row.simulation_only is True
                    for row in executions
                ),
            ),

            (
                "Database no authorized executions",
                all(
                    row.execution_authorized is False
                    for row in executions
                ),
            ),

            (
                "Database no performed executions",
                all(
                    row.execution_performed is False
                    for row in executions
                ),
            ),

            (
                "Database no gateway calls",
                all(
                    row.gateway_called is False
                    for row in executions
                ),
            ),

            (
                "Database no customer contacts",
                all(
                    row.customer_contacted is False
                    for row in executions
                ),
            ),

            (
                "Database no payment links",
                all(
                    row.payment_link_created is False
                    for row in executions
                ),
            ),

            (
                "Database read-only analytics",
                response.metadata.read_only is True,
            ),

            (
                "Database learning disabled",
                response.metadata.live_learning_enabled is False,
            ),

            (
                "Database deployment unapproved",
                response.metadata.deployment_status
                == "NOT_APPROVED",
            ),

            (
                "Database JSON round-trip",
                RecoveryAnalyticsResponse.model_validate_json(
                    response.model_dump_json()
                ) == response,
            ),
        )

        for description, condition in checks:

            v.check(description, condition)

    print("\nDATABASE RECOVERY ANALYTICS")

    print("-" * 65)

    print(
        response.model_dump_json(indent=2)
    )


async def main():

    verification = Verification()

    print("RECOVERY ANALYTICS VERIFICATION\n")

    try:

        verify_controlled(verification)

        verify_invalid(verification)

        verify_empty(

            verification,

            build({

                "decisions": [],

                "executions": [],
            }),
        )

        await verify_database(verification)

        start = datetime(

            1900, 1, 1,

            tzinfo=timezone.utc,
        )

        request = AnalyticsRequest(

            date_range=AnalyticsDateRange(

                start=start,

                end=start + timedelta(days=1),
            )
        )

        response = await service.get_analytics(

            request=request
        )

        verify_empty(

            verification,

            response,
        )

    except Exception as exc:

        verification.check(

            f"Unexpected error: "
            f"{type(exc).__name__}: {exc}",

            False,
        )

    finally:

        await close_database_connection()

    return verification.finish()


if __name__ == "__main__":

    raise SystemExit(
        asyncio.run(main())
    )