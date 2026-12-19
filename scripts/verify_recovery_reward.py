"""Verify reward calculation and learning protection."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import asyncio
import json
import sys

from datetime import datetime, timezone
from uuid import uuid4

from pydantic import ValidationError

from app.schemas.recovery_outcome import (
    FeedbackStatus,
    LearningMode,
    OutcomeReason,
    OutcomeSource,
    RecoveryOutcomeRequest,
    RecoveryOutcomeResult,
    RecoveryOutcomeStatus,
)

from app.schemas.recovery_reward import (
    RecoveryRewardResult,
)

from app.services.recovery_reward_service import (
    recovery_reward_service,
)


DEFAULT_PAYMENT_ID = verification_payment_id()


class Verification:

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

    def rejects(
        self,
        name,
        operation,
        expected_exception=ValidationError,
    ):

        try:

            operation()

        except expected_exception:

            self.check(name, True)

        except Exception as error:

            print(
                f"Unexpected exception: "
                f"{type(error).__name__}: {error}"
            )

            self.check(name, False)

        else:

            self.check(name, False)

    def summary(self):

        total = self.passed + self.failed

        success = total > 0 and self.failed == 0

        print("\n" + "=" * 70)

        print(
            "RECOVERY REWARD VERIFICATION SUMMARY"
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


def build_outcome(
    status=RecoveryOutcomeStatus.STOPPED,
    **overrides,
):

    source = (
        OutcomeSource.CONTROLLED_SIMULATION
        if status == RecoveryOutcomeStatus.SIMULATED
        else OutcomeSource.DATABASE
    )

    payload = {
        "outcome_id": uuid4(),
        "execution_id": uuid4(),
        "decision_id": uuid4(),

        "payment_id": (
            f"pay_controlled_{uuid4().hex}"
        ),

        "order_id": (
            f"order_controlled_{uuid4().hex}"
        ),

        "selected_action": "STOP_RETRY",
        "effective_action": "STOP_RETRY",

        "outcome_source": source,
        "outcome_status": status,

        "feedback_status":
            FeedbackStatus.NOT_ELIGIBLE,

        "outstanding_amount_paise": 0,

        "reasons": (
            OutcomeReason.LEARNING_DISABLED,
        ),

        "observed_at": datetime.now(timezone.utc),
    }

    payload.update(overrides)

    return RecoveryOutcomeResult(**payload)


def verify_safety(report, reward):

    expected = {
        "reward": None,
        "reward_assigned": False,
        "reward_eligible": False,
        "alpha_increment": 0,
        "beta_increment": 0,
        "recovered_amount_paise": 0,

        "feedback_status":
            FeedbackStatus.NOT_ELIGIBLE,

        "learning_mode": LearningMode.DISABLED,
        "simulation_only": True,
        "outcome_verified": False,
        "attribution_verified": False,
        "execution_authorized": False,
        "execution_performed": False,
        "learning_allowed": False,
        "feedback_expected": False,
        "posterior_updated": False,
        "deployment_status": "NOT_APPROVED",
    }

    for field, value in expected.items():

        report.check(
            f"{reward.outcome_status.value}: "
            f"safety {field}",
            getattr(reward, field) == value,
        )


def verify_identity(report, outcome, reward):

    fields = (
        "outcome_id",
        "execution_id",
        "decision_id",
        "payment_id",
        "selected_action",
        "effective_action",
        "outcome_source",
        "outcome_status",
    )

    for field in fields:

        report.check(
            f"Reward identity preserved: {field}",
            getattr(reward, field)
            == getattr(outcome, field),
        )


def verify_outcomes(report):

    print("\nREWARD OUTCOME VERIFICATION")

    cases = (
        (
            RecoveryOutcomeStatus.PENDING,
            OutcomeReason.PAYMENT_PENDING,
        ),
        (
            RecoveryOutcomeStatus.BLOCKED,
            OutcomeReason.EXECUTION_BLOCKED,
        ),
        (
            RecoveryOutcomeStatus.STOPPED,
            OutcomeReason.EXECUTION_STOPPED,
        ),
        (
            RecoveryOutcomeStatus.SIMULATED,
            OutcomeReason.SIMULATION_ONLY,
        ),
        (
            RecoveryOutcomeStatus.UNKNOWN,
            OutcomeReason.INSUFFICIENT_EVIDENCE,
        ),
    )

    for status, reason in cases:

        outcome = build_outcome(status)

        reward = recovery_reward_service.calculate(
            outcome=outcome,
        )

        verify_identity(
            report,
            outcome,
            reward,
        )

        verify_safety(
            report,
            reward,
        )

        report.check(
            f"{status.value}: classification reason",
            reason in reward.reasons,
        )

        report.check(
            f"{status.value}: deterministic UUID",
            reward.reward_id.version == 5,
        )

        repeated = recovery_reward_service.calculate(
            outcome=outcome,
        )

        report.check(
            f"{status.value}: repeated reward ID",
            repeated.reward_id == reward.reward_id,
        )

        report.check(
            f"{status.value}: no duplicate reasons",
            len(reward.reasons)
            == len(set(reward.reasons)),
        )

        report.check(
            f"{status.value}: JSON round trip",
            RecoveryRewardResult.model_validate_json(
                reward.model_dump_json()
            ) == reward,
        )

        report.check(
            f"{status.value}: timezone-aware timestamp",
            reward.calculated_at.utcoffset()
            is not None,
        )


def verify_invalid_outcomes(report):

    print("\nUNSAFE OUTCOME VERIFICATION")

    outcome = build_outcome()

    invalid_values = (
        (
            "outcome_status",
            RecoveryOutcomeStatus.SUCCESS,
        ),
        (
            "outcome_status",
            RecoveryOutcomeStatus.FAILED,
        ),
        ("simulation_only", False),
        ("execution_authorized", True),
        ("execution_performed", True),
        ("learning_allowed", True),
        ("feedback_expected", True),
        ("posterior_updated", True),
        ("attribution_verified", True),
        ("reward", 1),
        ("reward", 0),
        ("recovered_amount_paise", 50000),
        ("deployment_status", "APPROVED"),
        (
            "feedback_status",
            FeedbackStatus.ELIGIBLE,
        ),
        (
            "learning_mode",
            LearningMode.CONTROLLED_SIMULATION,
        ),
        ("payment_id", "invalid"),
        ("reasons", ()),
    )

    for field, value in invalid_values:

        report.rejects(
            f"Unsafe outcome rejected: {field}={value}",
            lambda: recovery_reward_service.calculate(
                outcome=outcome.model_copy(
                    update={
                        field: value,
                    }
                ),
            ),
        )

    report.rejects(
        "Unverified authorization cannot be bypassed",
        lambda: recovery_reward_service.calculate(
            outcome=outcome.model_copy(
                update={
                    "outcome_verified": True,
                }
            ),
        ),
        ValueError,
    )

    report.rejects(
        "Unvalidated dictionary rejected",
        lambda: recovery_reward_service.calculate(
            outcome={},
        ),
        TypeError,
    )


def verify_invalid_rewards(report):

    print("\nUNSAFE REWARD VERIFICATION")

    reward = recovery_reward_service.calculate(
        outcome=build_outcome(),
    )

    payload = reward.model_dump()

    invalid_values = (
        ("reward", 1),
        ("reward", 0),
        ("reward", -1),
        ("reward_assigned", True),
        ("reward_eligible", True),
        ("alpha_increment", 1),
        ("beta_increment", 1),
        ("alpha_increment", -1),
        ("beta_increment", -1),
        ("recovered_amount_paise", 50000),
        ("simulation_only", False),
        ("outcome_verified", True),
        ("attribution_verified", True),
        ("execution_authorized", True),
        ("execution_performed", True),
        ("learning_allowed", True),
        ("feedback_expected", True),
        ("posterior_updated", True),
        ("deployment_status", "APPROVED"),
        (
            "feedback_status",
            FeedbackStatus.ELIGIBLE,
        ),
        (
            "learning_mode",
            LearningMode.CONTROLLED_SIMULATION,
        ),
        (
            "outcome_status",
            RecoveryOutcomeStatus.SUCCESS,
        ),
        (
            "outcome_status",
            RecoveryOutcomeStatus.FAILED,
        ),
        (
            "outcome_source",
            OutcomeSource.CONTROLLED_SIMULATION,
        ),
        ("reasons", ()),
        (
            "reasons",
            (OutcomeReason.LEARNING_DISABLED,),
        ),
        (
            "reasons",
            reward.reasons + (reward.reasons[0],),
        ),
        ("calculated_at", datetime.now()),
        ("payment_id", "invalid"),
        ("force_learning", True),
    )

    for field, value in invalid_values:

        report.rejects(
            f"Unsafe reward rejected: {field}={value}",
            lambda: RecoveryRewardResult(
                **{
                    **payload,
                    field: value,
                }
            ),
        )

    report.rejects(
        "Reward result is immutable",
        lambda: setattr(
            reward,
            "reward",
            1,
        ),
    )


def verify_duplicate_identity(report):

    print("\nREWARD IDENTITY VERIFICATION")

    first = build_outcome()

    second = build_outcome()

    first_reward = recovery_reward_service.calculate(
        outcome=first,
    )

    second_reward = recovery_reward_service.calculate(
        outcome=second,
    )

    report.check(
        "Different outcomes have different reward IDs",
        first_reward.reward_id
        != second_reward.reward_id,
    )

    repeated = recovery_reward_service.calculate(
        outcome=first,
    )

    report.check(
        "Repeated calculation preserves reward ID",
        repeated.reward_id
        == first_reward.reward_id,
    )

    report.check(
        "Repeated calculation preserves zero increments",
        repeated.alpha_increment == 0
        and repeated.beta_increment == 0,
    )

    report.check(
        "Original outcome remains unchanged",
        first.reward is None
        and first.posterior_updated is False,
    )


async def verify_database(report, payment_id):

    from app.db.session import (
        AsyncSessionLocal,
        close_database_connection,
    )

    from app.services.recovery_execution_query_service import (
        recovery_execution_query_service,
    )

    from app.services.recovery_outcome_tracking_service import (
        recovery_outcome_tracking_service,
    )

    print("\nDATABASE REWARD INTEGRATION")

    try:

        async with AsyncSessionLocal() as session:

            async with session.begin():

                execution = (
                    await recovery_execution_query_service
                    .get_execution(
                        session,
                        payment_id=payment_id,
                    )
                )

                request = RecoveryOutcomeRequest(
                    payment_id=payment_id,
                    decision_id=execution.decision_id,
                    execution_id=execution.execution_id,
                )

                tracking = (
                    await recovery_outcome_tracking_service
                    .track(
                        session,
                        request=request,
                    )
                )

                outcome = tracking.outcome

                reward = (
                    recovery_reward_service.calculate(
                        outcome=outcome,
                    )
                )

                verify_identity(
                    report,
                    outcome,
                    reward,
                )

                verify_safety(
                    report,
                    reward,
                )

                repeated = (
                    recovery_reward_service.calculate(
                        outcome=outcome,
                    )
                )

                report.check(
                    "Database reward ID is deterministic",
                    repeated.reward_id == reward.reward_id,
                )

                final_execution = (
                    await recovery_execution_query_service
                    .get_execution(
                        session,
                        payment_id=payment_id,
                    )
                )

                report.check(
                    "Original execution remains unchanged",
                    final_execution == execution,
                )

                report.check(
                    "No pending database inserts",
                    not session.new,
                )

                report.check(
                    "No pending database updates",
                    not session.dirty,
                )

                report.check(
                    "No pending database deletions",
                    not session.deleted,
                )

                print("\nCALCULATED RECOVERY REWARD")

                print(
                    json.dumps(
                        reward.model_dump(mode="json"),
                        indent=4,
                    )
                )

    finally:

        await close_database_connection()


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--mode",
        choices=("unit", "database", "all"),
        default="all",
    )

    parser.add_argument(
        "--payment-id",
        default=DEFAULT_PAYMENT_ID,
    )

    args = parser.parse_args()

    report = Verification()

    try:

        if args.mode in ("unit", "all"):

            verify_outcomes(report)

            verify_invalid_outcomes(report)

            verify_invalid_rewards(report)

            verify_duplicate_identity(report)

        if args.mode in ("database", "all"):

            asyncio.run(
                verify_database(
                    report,
                    args.payment_id,
                )
            )

    except Exception as error:

        print(
            f"Verification error: "
            f"{type(error).__name__}: {error}"
        )

        report.check(
            "Reward verification completed",
            False,
        )

    return report.summary()


if __name__ == "__main__":

    sys.exit(main())