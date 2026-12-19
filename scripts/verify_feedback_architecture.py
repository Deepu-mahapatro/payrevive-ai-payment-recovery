"""Verify recovery outcome contracts and feedback safety."""

import sys

from dataclasses import FrozenInstanceError
from datetime import datetime, timezone
from uuid import uuid4

from pydantic import ValidationError

from app.core.feedback_policy import (
    FEEDBACK_SCHEMA_VERSION,
    NON_LEARNING_OUTCOMES,
    POTENTIAL_LEARNING_OUTCOMES,
    FeedbackPolicy,
    feedback_policy,
)

from app.schemas.recovery_outcome import (
    FeedbackStatus,
    LearningMode,
    OutcomeReason,
    OutcomeSource,
    RecoveryOutcomeRequest,
    RecoveryOutcomeResult,
    RecoveryOutcomeStatus,
)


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
        expected_exception,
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

        print("FEEDBACK ARCHITECTURE VERIFICATION SUMMARY")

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


def build_outcome_payload():

    return {
        "outcome_id": uuid4(),
        "payment_id": "pay_controlled_feedback_test",
        "decision_id": uuid4(),
        "execution_id": uuid4(),
        "order_id": "order_controlled_feedback_test",
        "selected_action": "STOP_RETRY",
        "effective_action": "STOP_RETRY",
        "outcome_source": OutcomeSource.DATABASE,
        "outcome_status": RecoveryOutcomeStatus.STOPPED,
        "feedback_status": FeedbackStatus.NOT_ELIGIBLE,
        "outstanding_amount_paise": 0,
        "recovered_amount_paise": 0,
        "currency": "INR",
        "outcome_verified": True,
        "attribution_verified": False,
        "simulation_only": True,
        "execution_authorized": False,
        "execution_performed": False,
        "learning_allowed": False,
        "feedback_expected": False,
        "posterior_updated": False,
        "reward": None,
        "learning_mode": LearningMode.DISABLED,
        "deployment_status": "NOT_APPROVED",
        "reasons": (
            OutcomeReason.EXECUTION_STOPPED,
            OutcomeReason.LEARNING_DISABLED,
        ),
        "observed_at": datetime.now(timezone.utc),
    }


def verify_policy(report):

    print("\nFEEDBACK POLICY VERIFICATION")

    expected_values = {
        "schema_version": FEEDBACK_SCHEMA_VERSION,
        "feedback_enabled": False,
        "live_learning_enabled": False,
        "posterior_updates_enabled": False,
        "controlled_learning_enabled": False,
        "simulation_only": True,
        "deployment_status": "NOT_APPROVED",
        "success_reward": 1,
        "failure_reward": 0,
        "initial_alpha": 1.0,
        "initial_beta": 1.0,
        "cache_ttl_seconds": 300,
    }

    for field, expected in expected_values.items():

        report.check(
            f"Policy: {field}",
            getattr(feedback_policy, field) == expected,
        )

    invalid_values = {
        "schema_version": "2.0.0",
        "feedback_enabled": True,
        "live_learning_enabled": True,
        "posterior_updates_enabled": True,
        "controlled_learning_enabled": True,
        "simulation_only": False,
        "deployment_status": "APPROVED",
        "success_reward": 2,
        "failure_reward": -1,
        "initial_alpha": 0,
        "initial_beta": -1,
        "cache_ttl_seconds": 0,
    }

    for field, value in invalid_values.items():

        report.rejects(
            f"Unsafe policy rejected: {field}",
            lambda: FeedbackPolicy(**{field: value}),
            ValueError,
        )

    report.rejects(
        "Feedback policy is immutable",
        lambda: setattr(
            feedback_policy,
            "live_learning_enabled",
            True,
        ),
        FrozenInstanceError,
    )

    report.check(
        "Learning outcome categories do not overlap",
        not (
            NON_LEARNING_OUTCOMES
            & POTENTIAL_LEARNING_OUTCOMES
        ),
    )

    report.check(
        "All outcome categories covered",
        (
            NON_LEARNING_OUTCOMES
            | POTENTIAL_LEARNING_OUTCOMES
        )
        == {
            status.value
            for status in RecoveryOutcomeStatus
        },
    )

    for status in RecoveryOutcomeStatus:

        report.check(
            f"Learning disabled for {status.value}",
            feedback_policy.allows_learning(
                outcome_status=status.value,
            ) is False,
        )

    report.check(
        "Unknown learning outcome rejected",
        feedback_policy.allows_learning(
            outcome_status="INVALID",
        ) is False,
    )


def verify_request(report):

    print("\nOUTCOME REQUEST VERIFICATION")

    payload = {
        "payment_id": "pay_controlled_feedback_test",
        "decision_id": uuid4(),
        "execution_id": uuid4(),
    }

    request = RecoveryOutcomeRequest(**payload)

    report.check(
        "Valid outcome request accepted",
        request.payment_id == payload["payment_id"],
    )

    report.check(
        "Decision identity preserved",
        request.decision_id == payload["decision_id"],
    )

    report.check(
        "Execution identity preserved",
        request.execution_id == payload["execution_id"],
    )

    report.rejects(
        "Invalid payment identifier rejected",
        lambda: RecoveryOutcomeRequest(
            **{
                **payload,
                "payment_id": "invalid_payment",
            }
        ),
        ValidationError,
    )

    report.rejects(
        "Invalid decision UUID rejected",
        lambda: RecoveryOutcomeRequest(
            **{
                **payload,
                "decision_id": "invalid",
            }
        ),
        ValidationError,
    )

    report.rejects(
        "Invalid execution UUID rejected",
        lambda: RecoveryOutcomeRequest(
            **{
                **payload,
                "execution_id": "invalid",
            }
        ),
        ValidationError,
    )

    report.rejects(
        "Unauthorized request field rejected",
        lambda: RecoveryOutcomeRequest(
            **{
                **payload,
                "learning_allowed": True,
            }
        ),
        ValidationError,
    )

    report.rejects(
        "Outcome request is immutable",
        lambda: setattr(
            request,
            "payment_id",
            "pay_modified",
        ),
        ValidationError,
    )


def verify_outcome(report):

    print("\nOUTCOME CONTRACT VERIFICATION")

    payload = build_outcome_payload()

    result = RecoveryOutcomeResult(**payload)

    report.check(
        "Valid stopped outcome accepted",
        result.outcome_status
        == RecoveryOutcomeStatus.STOPPED,
    )

    report.check(
        "Outcome identity preserved",
        result.outcome_id == payload["outcome_id"],
    )

    report.check(
        "Payment identity preserved",
        result.payment_id == payload["payment_id"],
    )

    report.check(
        "Decision identity preserved",
        result.decision_id == payload["decision_id"],
    )

    report.check(
        "Execution identity preserved",
        result.execution_id == payload["execution_id"],
    )

    report.check(
        "Stopped outcome has no reward",
        result.reward is None,
    )

    report.check(
        "Stopped outcome has no attributed recovery",
        result.recovered_amount_paise == 0,
    )

    report.check(
        "Stopped outcome is not learning eligible",
        result.feedback_status
        == FeedbackStatus.NOT_ELIGIBLE,
    )

    report.check(
        "Outcome JSON round trip",
        RecoveryOutcomeResult.model_validate_json(
            result.model_dump_json()
        ) == result,
    )

    report.rejects(
        "Outcome result is immutable",
        lambda: setattr(
            result,
            "learning_allowed",
            True,
        ),
        ValidationError,
    )

    for status in (
        RecoveryOutcomeStatus.PENDING,
        RecoveryOutcomeStatus.BLOCKED,
        RecoveryOutcomeStatus.STOPPED,
        RecoveryOutcomeStatus.UNKNOWN,
    ):

        candidate = RecoveryOutcomeResult(
            **{
                **payload,
                "outcome_status": status,
            }
        )

        report.check(
            f"Non-learning outcome accepted: {status.value}",
            candidate.reward is None
            and candidate.learning_allowed is False,
        )

    simulation = RecoveryOutcomeResult(
        **{
            **payload,
            "outcome_source": (
                OutcomeSource.CONTROLLED_SIMULATION
            ),
            "outcome_status": (
                RecoveryOutcomeStatus.SIMULATED
            ),
            "outcome_verified": False,
            "reasons": (
                OutcomeReason.SIMULATION_ONLY,
                OutcomeReason.LEARNING_DISABLED,
            ),
        }
    )

    report.check(
        "Controlled simulation accepted",
        simulation.outcome_status
        == RecoveryOutcomeStatus.SIMULATED,
    )

    report.check(
        "Controlled simulation has no reward",
        simulation.reward is None,
    )

    report.check(
        "Controlled simulation cannot update posterior",
        simulation.posterior_updated is False,
    )


def verify_unsafe_outcomes(report):

    print("\nOUTCOME SAFETY VERIFICATION")

    payload = build_outcome_payload()

    invalid_values = (
        ("simulation_only", False),
        ("execution_authorized", True),
        ("execution_performed", True),
        ("learning_allowed", True),
        ("feedback_expected", True),
        ("posterior_updated", True),
        ("attribution_verified", True),
        ("reward", 1),
        ("reward", 0),
        ("reward", -1),
        ("reward", 2),
        ("recovered_amount_paise", 50000),
        ("recovered_amount_paise", -1),
        ("outstanding_amount_paise", -1),
        ("deployment_status", "APPROVED"),
        ("learning_mode", LearningMode.CONTROLLED_SIMULATION),
        ("feedback_status", FeedbackStatus.ELIGIBLE),
        ("feedback_status", FeedbackStatus.PROCESSED),
        ("feedback_status", FeedbackStatus.PENDING),
        ("feedback_status", FeedbackStatus.REJECTED),
        ("outcome_status", RecoveryOutcomeStatus.SUCCESS),
        ("outcome_status", RecoveryOutcomeStatus.FAILED),
        ("outcome_status", RecoveryOutcomeStatus.SIMULATED),
        ("outcome_source", OutcomeSource.CONTROLLED_SIMULATION),
        ("currency", "inr"),
        ("payment_id", "invalid"),
        ("reasons", ()),
        ("observed_at", datetime.now()),
        ("simulation_only", "true"),
        ("outstanding_amount_paise", "500"),
    )

    for field, value in invalid_values:

        report.rejects(
            f"Unsafe outcome rejected: {field}={value}",
            lambda: RecoveryOutcomeResult(
                **{
                    **payload,
                    field: value,
                }
            ),
            ValidationError,
        )

    report.rejects(
        "Unknown outcome field rejected",
        lambda: RecoveryOutcomeResult(
            **{
                **payload,
                "force_learning": True,
            }
        ),
        ValidationError,
    )


def main():

    report = Verification()

    try:

        verify_policy(report)

        verify_request(report)

        verify_outcome(report)

        verify_unsafe_outcomes(report)

    except Exception as error:

        print(
            f"Verification error: "
            f"{type(error).__name__}: {error}"
        )

        report.check(
            "Architecture verification completed",
            False,
        )

    return report.summary()


if __name__ == "__main__":

    sys.exit(main())