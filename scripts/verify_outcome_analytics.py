"""Verify outcome, feedback and learning analytics."""

import asyncio

from copy import deepcopy

from collections import Counter

from datetime import datetime, timedelta, timezone

from decimal import Decimal

from sqlalchemy import select

from app.db.models.recovery_outcome import RecoveryOutcome

from app.db.models.recovery_feedback import RecoveryFeedback

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.schemas.analytics import (
    AnalyticsRequest,
    AnalyticsDateRange,
)

from app.schemas.outcome_analytics import (
    OutcomeAnalyticsResponse,
)

from app.services.outcome_analytics_service import (
    outcome_analytics_service,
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

        print("OUTCOME AND LEARNING ANALYTICS VERIFICATION")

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


service = outcome_analytics_service


def safety_fields():

    return {

        "outcome_verified": False,

        "attribution_verified": False,

        "simulation_only": True,

        "execution_authorized": False,

        "execution_performed": False,

        "learning_allowed": False,

        "feedback_expected": False,

        "posterior_updated": False,

        "learning_mode": "DISABLED",

        "deployment_status": "NOT_APPROVED",

        "recovered_amount_paise": 0,

        "reward": None,
    }


def controlled_data():

    first_outcome = {

        "id": 1,

        "execution_id": 101,

        "decision_id": 201,

        "payment_id": 301,

        "outcome_source": "DATABASE",

        "outcome_status": "BLOCKED",

        "feedback_status": "NOT_ELIGIBLE",

        "selected_action": "DELAYED_RETRY",

        "effective_action": "MANUAL_REVIEW",

        "observation": {

            "payment_status": "failed",

            "order_status": "attempted",

            "currency": "INR",
        },

        "reasons": [

            "EXECUTION_NOT_AUTHORIZED",

            "OUTCOME_NOT_VERIFIED",
        ],

        **safety_fields(),
    }

    second_outcome = deepcopy(first_outcome)

    second_outcome.update({

        "id": 2,

        "execution_id": 102,

        "decision_id": 202,

        "payment_id": 302,

        "outcome_status": "STOPPED",

        "selected_action": "STOP_RETRY",

        "effective_action": "STOP_RETRY",

        "observation": {

            "payment_status": "failed",

            "order_status": "paid",

            "currency": "INR",
        },
    })

    third_outcome = deepcopy(first_outcome)

    third_outcome.update({

        "id": 3,

        "execution_id": 103,

        "decision_id": 203,

        "payment_id": 303,

        "observation": {

            "payment_status": "failed",

            "order_status": None,

            "currency": "INR",
        },

        "reasons": [

            "EXECUTION_NOT_AUTHORIZED",

            "OUTCOME_NOT_VERIFIED",

            "OUTCOME_NOT_VERIFIED",
        ],
    })

    first_feedback = {

        "id": 401,

        "outcome_id": 1,

        "feedback_status": "NOT_ELIGIBLE",

        "reward_assigned": False,

        "reward_eligible": False,

        "alpha_increment": 0,

        "beta_increment": 0,

        "reasons": [

            "OUTCOME_NOT_VERIFIED",

            "LEARNING_DISABLED",
        ],

        **safety_fields(),
    }

    second_feedback = deepcopy(first_feedback)

    second_feedback.update({

        "id": 402,

        "outcome_id": 2,

        "reasons": [

            "OUTCOME_NOT_VERIFIED",

            "LEARNING_DISABLED",

            "LEARNING_DISABLED",
        ],
    })

    return {

        "outcomes": [

            first_outcome,

            second_outcome,

            third_outcome,
        ],

        "feedback": [

            first_feedback,

            second_feedback,
        ],
    }


def build(data):

    return service.build_response(

        request=AnalyticsRequest(),

        data=data,

        source="CONTROLLED_TEST",
    )


def distribution_counts(distribution):

    return {

        item.category: item.count

        for item in distribution.items
    }


def verify_controlled(v):

    response = build(
        controlled_data()
    )

    outcomes = response.outcomes

    feedback = response.feedback

    learning = response.learning

    safety = response.safety

    checks = (

        (
            "Controlled outcome count",
            outcomes.total_recovery_outcomes == 3,
        ),

        (
            "Blocked outcomes",
            outcomes.blocked_outcomes == 2,
        ),

        (
            "Stopped outcomes",
            outcomes.stopped_outcomes == 1,
        ),

        (
            "Verified successful recoveries",
            outcomes.verified_successful_recoveries == 0,
        ),

        (
            "Verified failed recoveries",
            outcomes.verified_failed_recoveries == 0,
        ),

        (
            "Verified terminal outcomes",
            outcomes.verified_terminal_outcomes == 0,
        ),

        (
            "Recovery success rate unavailable",
            outcomes.recovery_success_rate is None,
        ),

        (
            "Verified recovered revenue",
            outcomes.verified_recovered_amount_paise == 0,
        ),

        (
            "Controlled feedback count",
            feedback.total_feedback_records == 2,
        ),

        (
            "Eligible feedback records",
            feedback.eligible_feedback_records == 0,
        ),

        (
            "Assigned rewards",
            feedback.assigned_rewards == 0,
        ),

        (
            "Posterior updates",
            feedback.posterior_updates == 0,
        ),

        (
            "Learning feedback count",
            learning.total_feedback_records == 2,
        ),

        (
            "Ineligible feedback count",
            learning.ineligible_feedback_records == 2,
        ),

        (
            "Learning eligible count",
            learning.eligible_feedback_records == 0,
        ),

        (
            "Learning assigned rewards",
            learning.assigned_rewards == 0,
        ),

        (
            "Alpha increment",
            learning.alpha_increment == 0,
        ),

        (
            "Beta increment",
            learning.beta_increment == 0,
        ),

        (
            "Learning posterior updates",
            learning.posterior_updates == 0,
        ),

        (
            "Average reward unavailable",
            learning.average_reward is None,
        ),

        (
            "Learning permission disabled",
            learning.learning_allowed is False,
        ),

        (
            "Live learning disabled",
            learning.live_learning_enabled is False,
        ),

        (
            "Learning mode",
            learning.learning_mode == "DISABLED",
        ),

        (
            "Deployment status",
            learning.deployment_status == "NOT_APPROVED",
        ),

        (
            "Outcomes with feedback",
            response.outcomes_with_feedback == 2,
        ),

        (
            "Outcomes without feedback",
            response.outcomes_without_feedback == 1,
        ),

        (
            "Feedback coverage",
            response.feedback_coverage
            == Decimal("66.67"),
        ),

        (
            "Outcome status distribution",
            response.outcome_status_distribution.total == 3,
        ),

        (
            "Selected action distribution",
            response.selected_action_distribution.total == 3,
        ),

        (
            "Effective action distribution",
            response.effective_action_distribution.total == 3,
        ),

        (
            "Feedback status distribution",
            response.feedback_status_distribution.total == 2,
        ),

        (
            "Outcome reason occurrences",
            response.outcome_reason_distribution.total == 6,
        ),

        (
            "Feedback reason occurrences",
            response.feedback_reason_distribution.total == 4,
        ),

        (
            "Duplicate outcome reasons counted once",
            distribution_counts(
                response.outcome_reason_distribution
            )["OUTCOME_NOT_VERIFIED"] == 3,
        ),

        (
            "Duplicate feedback reasons counted once",
            distribution_counts(
                response.feedback_reason_distribution
            )["LEARNING_DISABLED"] == 2,
        ),

        (
            "Observed payment distribution",
            distribution_counts(
                response.observed_payment_status_distribution
            ) == {"failed": 3},
        ),

        (
            "Observed order distribution",
            distribution_counts(
                response.observed_order_status_distribution
            ) == {
                "attempted": 1,
                "paid": 1,
                "UNAVAILABLE": 1,
            },
        ),

        (
            "Simulation-only outcomes",
            safety.simulation_only_outcomes == 3,
        ),

        (
            "Simulation-only feedback",
            safety.simulation_only_feedback_records == 2,
        ),

        (
            "No verified outcomes",
            safety.verified_outcomes == 0,
        ),

        (
            "No verified attributions",
            safety.verified_attributions == 0,
        ),

        (
            "No authorized executions",
            safety.authorized_executions == 0,
        ),

        (
            "No performed executions",
            safety.performed_executions == 0,
        ),

        (
            "No unverified recovered revenue",
            safety.verified_recovered_amount_paise == 0,
        ),

        (
            "Controlled source",
            response.metadata.source == "CONTROLLED_TEST",
        ),

        (
            "Read-only analytics",
            response.metadata.read_only is True,
        ),

        (
            "JSON round-trip",
            OutcomeAnalyticsResponse.model_validate_json(
                response.model_dump_json()
            ) == response,
        ),
    )

    for description, condition in checks:

        v.check(description, condition)


def verify_invalid(v):

    common_cases = (

        ("simulation_only", False),

        ("outcome_verified", True),

        ("attribution_verified", True),

        ("execution_authorized", True),

        ("execution_performed", True),

        ("learning_allowed", True),

        ("feedback_expected", True),

        ("posterior_updated", True),

        ("learning_mode", "LIVE"),

        ("deployment_status", "APPROVED"),

        ("reward", 1),

        ("recovered_amount_paise", 100),

        ("recovered_amount_paise", False),

        ("reasons", []),

        ("reasons", [""]),

        ("reasons", "INVALID"),
    )

    outcome_cases = common_cases + (

        ("outcome_source", "UNKNOWN"),

        ("outcome_status", "SUCCESS"),

        ("feedback_status", "ELIGIBLE"),

        ("effective_action", "IMMEDIATE_RETRY"),

        ("observation", None),

        ("observation", {}),

        ("observation", {

            "payment_status": "failed",

            "order_status": None,

            "currency": "USD",
        }),
    )

    feedback_cases = common_cases + (

        ("feedback_status", "ELIGIBLE"),

        ("reward_assigned", True),

        ("reward_eligible", True),

        ("alpha_increment", 1),

        ("beta_increment", 1),

        ("alpha_increment", False),

        ("outcome_id", 999),
    )

    for section, cases in (

        ("outcomes", outcome_cases),

        ("feedback", feedback_cases),
    ):

        for field, value in cases:

            data = controlled_data()

            data[section][0][field] = value

            v.rejects(

                f"Invalid record rejected: "
                f"{section}.{field}={value}",

                lambda data=data: build(data),
            )

    for field in (

        "id",

        "execution_id",

        "decision_id",

        "payment_id",
    ):

        data = controlled_data()

        data["outcomes"][1][field] = (
            data["outcomes"][0][field]
        )

        v.rejects(

            f"Duplicate outcome identity: {field}",

            lambda data=data: build(data),
        )

    for field in (

        "id",

        "outcome_id",
    ):

        data = controlled_data()

        data["feedback"][1][field] = (
            data["feedback"][0][field]
        )

        v.rejects(

            f"Duplicate feedback identity: {field}",

            lambda data=data: build(data),
        )


def verify_empty(v, response):

    checks = (

        (
            "Empty outcome count",
            response.outcomes.total_recovery_outcomes == 0,
        ),

        (
            "Empty feedback count",
            response.feedback.total_feedback_records == 0,
        ),

        (
            "Empty recovery success rate",
            response.outcomes.recovery_success_rate is None,
        ),

        (
            "Empty feedback coverage",
            response.feedback_coverage is None,
        ),

        (
            "Empty reward average",
            response.learning.average_reward is None,
        ),

        (
            "Empty posterior updates",
            response.learning.posterior_updates == 0,
        ),

        (
            "Empty reason distributions",
            response.outcome_reason_distribution.total == 0
            and response.feedback_reason_distribution.total == 0,
        ),

        (
            "Empty recovered revenue",
            response.outcomes.verified_recovered_amount_paise == 0,
        ),
    )

    for description, condition in checks:

        v.check(description, condition)


def verify_coverage(v):

    data = controlled_data()

    data["feedback"] = []

    response = build(data)

    v.check(

        "No feedback coverage is zero",

        response.feedback_coverage
        == Decimal("0.00"),
    )

    v.check(

        "All outcomes missing feedback",

        response.outcomes_without_feedback == 3,
    )

    data = controlled_data()

    third_feedback = deepcopy(
        data["feedback"][0]
    )

    third_feedback.update({

        "id": 403,

        "outcome_id": 3,
    })

    data["feedback"].append(
        third_feedback
    )

    response = build(data)

    v.check(

        "Complete feedback coverage",

        response.feedback_coverage
        == Decimal("100.00"),
    )

    v.check(

        "No missing feedback",

        response.outcomes_without_feedback == 0,
    )


async def verify_database(v):

    request = AnalyticsRequest()

    response = await service.get_analytics(

        request=request
    )

    filters = (

        RecoveryOutcome.currency
        == request.currency,

        RecoveryOutcome.created_at
        >= request.date_range.start,

        RecoveryOutcome.created_at
        < request.date_range.end,
    )

    async with AsyncSessionLocal() as session:

        outcome_result = await session.execute(

            select(RecoveryOutcome).where(
                *filters
            )
        )

        outcomes = outcome_result.scalars().all()

        feedback_result = await session.execute(

            select(RecoveryFeedback)

            .join(

                RecoveryOutcome,

                RecoveryOutcome.id
                == RecoveryFeedback.outcome_id,
            )

            .where(*filters)
        )

        feedback = feedback_result.scalars().all()

        outcome_reasons = Counter()

        feedback_reasons = Counter()

        for row in outcomes:

            outcome_reasons.update({

                reason.strip()

                for reason in row.reasons
            })

        for row in feedback:

            feedback_reasons.update({

                reason.strip()

                for reason in row.reasons
            })

        expected_coverage = (

            Decimal(len(feedback))
            / Decimal(len(outcomes))
            * Decimal(100)

            if outcomes

            else None
        )

        actual_coverage = response.feedback_coverage

        coverage_matches = (

            actual_coverage is None

            if expected_coverage is None

            else (

                actual_coverage is not None

                and abs(
                    actual_coverage - expected_coverage
                ) <= Decimal("0.005")
            )
        )

        checks = (

            (
                "Database source",
                response.metadata.source == "DATABASE",
            ),

            (
                "Database outcome count",
                response.outcomes.total_recovery_outcomes
                == len(outcomes),
            ),

            (
                "Database blocked outcomes",
                response.outcomes.blocked_outcomes
                == sum(
                    row.outcome_status == "BLOCKED"
                    for row in outcomes
                ),
            ),

            (
                "Database stopped outcomes",
                response.outcomes.stopped_outcomes
                == sum(
                    row.outcome_status == "STOPPED"
                    for row in outcomes
                ),
            ),

            (
                "Database feedback count",
                response.feedback.total_feedback_records
                == len(feedback),
            ),

            (
                "Database outcomes with feedback",
                response.outcomes_with_feedback
                == len({row.outcome_id for row in feedback}),
            ),

            (
                "Database missing feedback",
                response.outcomes_without_feedback
                == len(outcomes) - len(feedback),
            ),

            (
                "Database feedback coverage",
                coverage_matches,
            ),

            (
                "Database outcome reasons",
                distribution_counts(
                    response.outcome_reason_distribution
                ) == dict(outcome_reasons),
            ),

            (
                "Database feedback reasons",
                distribution_counts(
                    response.feedback_reason_distribution
                ) == dict(feedback_reasons),
            ),

            (
                "Database reward eligibility",
                all(
                    row.reward_eligible is False
                    for row in feedback
                ),
            ),

            (
                "Database unassigned rewards",
                all(
                    row.reward is None
                    and row.reward_assigned is False
                    for row in feedback
                ),
            ),

            (
                "Database alpha increments",
                response.learning.alpha_increment
                == sum(
                    row.alpha_increment
                    for row in feedback
                ),
            ),

            (
                "Database beta increments",
                response.learning.beta_increment
                == sum(
                    row.beta_increment
                    for row in feedback
                ),
            ),

            (
                "Database posterior updates",
                response.learning.posterior_updates
                == sum(
                    row.posterior_updated
                    for row in feedback
                ),
            ),

            (
                "Database recovered amount",
                response.outcomes.verified_recovered_amount_paise
                == sum(
                    row.recovered_amount_paise
                    for row in outcomes
                ) == 0,
            ),

            (
                "Database recovery rate unavailable",
                response.outcomes.recovery_success_rate is None,
            ),

            (
                "Database simulation-only outcomes",
                all(
                    row.simulation_only is True
                    for row in outcomes
                ),
            ),

            (
                "Database simulation-only feedback",
                all(
                    row.simulation_only is True
                    for row in feedback
                ),
            ),

            (
                "Database learning disabled",
                response.learning.live_learning_enabled is False,
            ),

            (
                "Database read-only analytics",
                response.metadata.read_only is True,
            ),

            (
                "Database deployment unapproved",
                response.metadata.deployment_status
                == "NOT_APPROVED",
            ),

            (
                "Database JSON round-trip",
                OutcomeAnalyticsResponse.model_validate_json(
                    response.model_dump_json()
                ) == response,
            ),
        )

        for description, condition in checks:

            v.check(description, condition)

    print("\nDATABASE OUTCOME AND LEARNING ANALYTICS")

    print("-" * 65)

    print(
        response.model_dump_json(indent=2)
    )


async def main():

    verification = Verification()

    print(
        "OUTCOME AND LEARNING ANALYTICS VERIFICATION\n"
    )

    try:

        verify_controlled(verification)

        verify_invalid(verification)

        verify_coverage(verification)

        verify_empty(

            verification,

            build({

                "outcomes": [],

                "feedback": [],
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