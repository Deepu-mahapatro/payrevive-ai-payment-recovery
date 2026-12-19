"""Verify recovery outcome classification and safety."""

import sys

from pydantic import ValidationError

from app.schemas.outcome_classification import (
    OutcomeClassificationRequest,
    OutcomeClassificationResult,
)

from app.schemas.recovery_outcome import (
    FeedbackStatus,
    LearningMode,
    OutcomeReason,
    OutcomeSource,
    RecoveryOutcomeStatus,
)

from app.services.outcome_classification_service import (
    outcome_classification_service,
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
            "OUTCOME CLASSIFICATION VERIFICATION SUMMARY"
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


def build_request(**overrides):

    payload = {
        "outcome_source": OutcomeSource.DATABASE,
        "execution_status": "STOPPED",
        "payment_status": "failed",
        "order_status": "paid",
        "outstanding_amount_paise": 0,
    }

    payload.update(overrides)

    return OutcomeClassificationRequest(**payload)


def classify(**overrides):

    return outcome_classification_service.classify(
        request=build_request(**overrides),
    )


def verify_classification(report):

    print("\nOUTCOME CLASSIFICATION")

    cases = (
        (
            OutcomeSource.DATABASE,
            "STOPPED",
            RecoveryOutcomeStatus.STOPPED,
            OutcomeReason.EXECUTION_STOPPED,
        ),
        (
            OutcomeSource.DATABASE,
            "BLOCKED",
            RecoveryOutcomeStatus.BLOCKED,
            OutcomeReason.EXECUTION_BLOCKED,
        ),
        (
            OutcomeSource.CONTROLLED_SIMULATION,
            "STOPPED",
            RecoveryOutcomeStatus.SIMULATED,
            OutcomeReason.SIMULATION_ONLY,
        ),
        (
            OutcomeSource.CONTROLLED_SIMULATION,
            "BLOCKED",
            RecoveryOutcomeStatus.SIMULATED,
            OutcomeReason.SIMULATION_ONLY,
        ),
        (
            OutcomeSource.CONTROLLED_SIMULATION,
            "SIMULATED",
            RecoveryOutcomeStatus.SIMULATED,
            OutcomeReason.SIMULATION_ONLY,
        ),
        (
            OutcomeSource.CONTROLLED_SIMULATION,
            "MANUAL_REVIEW_REQUIRED",
            RecoveryOutcomeStatus.SIMULATED,
            OutcomeReason.SIMULATION_ONLY,
        ),
    )

    for source, status, expected, reason in cases:

        result = classify(
            outcome_source=source,
            execution_status=status,
        )

        label = f"{source.value}/{status}"

        report.check(
            f"{label}: classification",
            result.outcome_status == expected,
        )

        report.check(
            f"{label}: source preserved",
            result.outcome_source == source,
        )

        report.check(
            f"{label}: classification reason",
            reason in result.reasons,
        )

        report.check(
            f"{label}: deterministic classification",
            result == classify(
                outcome_source=source,
                execution_status=status,
            ),
        )

        report.check(
            f"{label}: JSON round trip",
            OutcomeClassificationResult.model_validate_json(
                result.model_dump_json()
            ) == result,
        )

        expected_safety = {
            "feedback_status":
                FeedbackStatus.NOT_ELIGIBLE,

            "outcome_verified": False,
            "attribution_verified": False,
            "simulation_only": True,
            "execution_authorized": False,
            "execution_performed": False,
            "learning_allowed": False,
            "feedback_expected": False,
            "posterior_updated": False,
            "recovered_amount_paise": 0,
            "reward": None,
            "learning_mode": LearningMode.DISABLED,
            "deployment_status": "NOT_APPROVED",
        }

        for field, value in expected_safety.items():

            report.check(
                f"{label}: safety {field}",
                getattr(result, field) == value,
            )


def verify_payment_states(report):

    print("\nPAYMENT STATE CLASSIFICATION")

    payment_states = (
        "created",
        "authorized",
        "captured",
        "failed",
        "refunded",
        "unknown",
        None,
    )

    order_states = (
        "created",
        "attempted",
        "paid",
        "unknown",
        None,
    )

    for payment_status in payment_states:

        for order_status in order_states:

            for execution_status in (
                "STOPPED",
                "BLOCKED",
            ):

                result = classify(
                    payment_status=payment_status,
                    order_status=order_status,
                    execution_status=execution_status,
                )

                expected = RecoveryOutcomeStatus(
                    execution_status
                )

                report.check(
                    f"{payment_status}/{order_status}/"
                    f"{execution_status}: no false attribution",
                    result.outcome_status == expected
                    and result.reward is None
                    and result.recovered_amount_paise == 0
                    and result.attribution_verified is False
                    and result.learning_allowed is False,
                )


def verify_amounts(report):

    print("\nOUTSTANDING AMOUNT VERIFICATION")

    for amount in (
        None,
        0,
        100,
        50000,
        10000000,
    ):

        result = classify(
            outstanding_amount_paise=amount,
        )

        report.check(
            f"Outstanding amount {amount}: no reward",
            result.reward is None
            and result.recovered_amount_paise == 0,
        )


def verify_invalid_requests(report):

    print("\nINVALID CLASSIFICATION REQUESTS")

    invalid_values = (
        ("execution_status", "SUCCESS"),
        ("execution_status", "FAILED"),
        ("execution_status", "PENDING"),
        ("execution_status", "UNKNOWN"),
        ("execution_status", "SIMULATED"),
        ("execution_status", "MANUAL_REVIEW_REQUIRED"),
        ("execution_status", "INVALID"),
        ("outcome_source", "INVALID"),
        ("outstanding_amount_paise", -1),
        ("outstanding_amount_paise", "500"),
        ("outstanding_amount_paise", True),
        ("payment_status", 123),
        ("payment_status", "x" * 51),
        ("order_status", 123),
        ("order_status", "x" * 51),
        ("simulation_only", False),
        ("execution_authorized", True),
        ("execution_performed", True),
        ("learning_allowed", True),
        ("feedback_expected", True),
        ("deployment_status", "APPROVED"),
        ("force_learning", True),
    )

    for field, value in invalid_values:

        report.rejects(
            f"Invalid request rejected: {field}={value}",
            lambda: build_request(
                **{field: value}
            ),
        )

    request = build_request()

    report.rejects(
        "Request is immutable",
        lambda: setattr(
            request,
            "execution_status",
            "FAILED",
        ),
    )

    report.rejects(
        "Unvalidated dictionary rejected",
        lambda: outcome_classification_service.classify(
            request={},
        ),
        TypeError,
    )

    report.rejects(
        "Unsafe model copy rejected",
        lambda: outcome_classification_service.classify(
            request=request.model_copy(
                update={
                    "execution_authorized": True,
                }
            ),
        ),
    )


def verify_invalid_results(report):

    print("\nINVALID CLASSIFICATION RESULTS")

    result = classify()

    payload = result.model_dump()

    invalid_values = (
        ("outcome_status", RecoveryOutcomeStatus.SUCCESS),
        ("outcome_status", RecoveryOutcomeStatus.FAILED),
        ("outcome_status", RecoveryOutcomeStatus.PENDING),
        ("outcome_status", RecoveryOutcomeStatus.UNKNOWN),
        ("outcome_status", RecoveryOutcomeStatus.SIMULATED),
        ("outcome_status", RecoveryOutcomeStatus.BLOCKED),
        ("outcome_source", OutcomeSource.CONTROLLED_SIMULATION),
        ("feedback_status", FeedbackStatus.ELIGIBLE),
        ("feedback_status", FeedbackStatus.PROCESSED),
        ("outcome_verified", True),
        ("attribution_verified", True),
        ("simulation_only", False),
        ("execution_authorized", True),
        ("execution_performed", True),
        ("learning_allowed", True),
        ("feedback_expected", True),
        ("posterior_updated", True),
        ("recovered_amount_paise", 50000),
        ("reward", 1),
        ("reward", 0),
        ("learning_mode", LearningMode.CONTROLLED_SIMULATION),
        ("deployment_status", "APPROVED"),
        ("reasons", ()),
        (
            "reasons",
            (OutcomeReason.EXECUTION_STOPPED,),
        ),
        (
            "reasons",
            result.reasons + (
                OutcomeReason.EXECUTION_STOPPED,
            ),
        ),
        ("force_learning", True),
    )

    for field, value in invalid_values:

        report.rejects(
            f"Unsafe result rejected: {field}={value}",
            lambda: OutcomeClassificationResult(
                **{
                    **payload,
                    field: value,
                }
            ),
        )

    report.rejects(
        "Classification result is immutable",
        lambda: setattr(
            result,
            "learning_allowed",
            True,
        ),
    )


def verify_required_reasons(report):

    print("\nSAFETY REASON VERIFICATION")

    result = classify()

    required_reasons = (
        OutcomeReason.EXECUTION_STOPPED,
        OutcomeReason.EXECUTION_NOT_AUTHORIZED,
        OutcomeReason.EXECUTION_NOT_PERFORMED,
        OutcomeReason.ATTRIBUTION_NOT_VERIFIED,
        OutcomeReason.OUTCOME_NOT_VERIFIED,
        OutcomeReason.LEARNING_DISABLED,
        OutcomeReason.DEPLOYMENT_NOT_APPROVED,
    )

    for reason in required_reasons:

        report.check(
            f"Required reason: {reason.value}",
            reason in result.reasons,
        )

        report.rejects(
            f"Missing reason rejected: {reason.value}",
            lambda: OutcomeClassificationResult(
                **{
                    **result.model_dump(),
                    "reasons": tuple(
                        item
                        for item in result.reasons
                        if item != reason
                    ),
                }
            ),
        )


def main():

    report = Verification()

    try:

        verify_classification(report)

        verify_payment_states(report)

        verify_amounts(report)

        verify_invalid_requests(report)

        verify_invalid_results(report)

        verify_required_reasons(report)

    except Exception as error:

        print(
            f"Verification error: "
            f"{type(error).__name__}: {error}"
        )

        report.check(
            "Classification verification completed",
            False,
        )

    return report.summary()


if __name__ == "__main__":

    sys.exit(main())