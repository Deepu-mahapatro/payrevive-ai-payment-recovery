"""Verify recovery outcome tracking against stored records."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import asyncio
import json
import sys

from datetime import datetime, timedelta
from uuid import uuid4

from pydantic import ValidationError

from sqlalchemy import func, select

from app.core.exceptions import (
    ResourceConflictError,
    ResourceNotFoundError,
)

from app.db.models.order import Order
from app.db.models.payment import Payment

from app.db.models.recovery_execution import (
    RecoveryExecution,
)

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.schemas.recovery_outcome import (
    FeedbackStatus,
    LearningMode,
    OutcomeSource,
    RecoveryOutcomeRequest,
    RecoveryOutcomeStatus,
)

from app.schemas.recovery_outcome_tracking import (
    RecoveryPaymentObservation,
    RecoveryOutcomeTrackingResult,
)

from app.services.recovery_execution_query_service import (
    recovery_execution_query_service,
)

from app.services.recovery_outcome_tracking_service import (
    recovery_outcome_tracking_service,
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

    async def rejects_async(
        self,
        name,
        operation,
        expected_exception,
    ):

        try:

            await operation()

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
            "RECOVERY OUTCOME TRACKING VERIFICATION SUMMARY"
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


async def count_records(session):

    counts = {}

    for model in (
        Payment,
        Order,
        RecoveryExecution,
    ):

        counts[model.__tablename__] = (
            await session.execute(
                select(func.count()).select_from(model)
            )
        ).scalar_one()

    return counts


def verify_safety(report, outcome):

    print("\nOUTCOME SAFETY VERIFICATION")

    expected = {
        "outcome_source": OutcomeSource.DATABASE,
        "feedback_status": FeedbackStatus.NOT_ELIGIBLE,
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

    for field, value in expected.items():

        report.check(
            f"Outcome safety: {field}",
            getattr(outcome, field) == value,
        )


def verify_observation(
    report,
    result,
    execution,
):

    print("\nPAYMENT OBSERVATION VERIFICATION")

    observation = result.observation
    outcome = result.outcome

    report.check(
        "Payment observation identity preserved",
        observation.payment_id == execution.payment_id,
    )

    report.check(
        "Order observation identity preserved",
        observation.order_id == execution.order_id,
    )

    report.check(
        "Observation currency preserved",
        observation.currency == execution.currency,
    )

    report.check(
        "Payment amount positive",
        observation.payment_amount_paise > 0,
    )

    report.check(
        "Payment status available",
        bool(observation.payment_status),
    )

    report.check(
        "Order status available",
        bool(observation.order_status),
    )

    report.check(
        "Order amount reconciled",
        (
            observation.order_amount_paid_paise
            + observation.order_amount_due_paise
        ) == observation.order_amount_paise,
    )

    report.check(
        "Outstanding amount uses current order",
        outcome.outstanding_amount_paise
        == observation.order_amount_due_paise,
    )

    report.check(
        "Payment capture state is boolean",
        type(observation.payment_captured) is bool,
    )

    report.check(
        "Order attempts available",
        observation.order_attempts >= 0,
    )

    report.check(
        "Payment timestamp timezone-aware",
        observation.payment_updated_at.utcoffset()
        is not None,
    )

    report.check(
        "Order timestamp timezone-aware",
        observation.order_updated_at.utcoffset()
        is not None,
    )

    report.check(
        "Observation timestamp timezone-aware",
        observation.observed_at.utcoffset()
        is not None,
    )

    report.check(
        "Observation follows execution",
        observation.observed_at
        >= execution.created_at,
    )

    report.check(
        "Outcome observation timestamp preserved",
        outcome.observed_at
        == observation.observed_at,
    )

    report.check(
        "Tracking JSON round trip",
        RecoveryOutcomeTrackingResult.model_validate_json(
            result.model_dump_json()
        ) == result,
    )


def verify_invalid_observations(
    report,
    observation,
):

    print("\nINVALID OBSERVATION VERIFICATION")

    payload = observation.model_dump()

    invalid_values = (
        ("payment_id", "invalid"),
        ("payment_amount_paise", 0),
        ("payment_amount_paise", -1),
        ("payment_amount_paise", "50000"),
        ("payment_captured", "true"),
        ("order_amount_paid_paise", -1),
        ("order_amount_due_paise", -1),
        ("order_attempts", -1),
        ("currency", "inr"),
        ("order_id", None),
        ("order_status", None),
        ("order_amount_paise", None),
        ("order_amount_paid_paise", None),
        ("order_amount_due_paise", None),
        ("order_attempts", None),
        ("order_updated_at", None),
        ("payment_updated_at", datetime.now()),
        ("observed_at", datetime.now()),
        (
            "order_amount_due_paise",
            observation.order_amount_due_paise + 1,
        ),
        ("force_learning", True),
    )

    for field, value in invalid_values:

        report.rejects(
            f"Invalid observation rejected: {field}",
            lambda: RecoveryPaymentObservation(
                **{
                    **payload,
                    field: value,
                }
            ),
            ValidationError,
        )

    report.rejects(
        "Observation is immutable",
        lambda: setattr(
            observation,
            "payment_status",
            "modified",
        ),
        ValidationError,
    )


def verify_controlled_observations(
    report,
    request,
    execution,
    observation,
):

    print("\nCONTROLLED OBSERVATION VERIFICATION")

    cases = (
        ("failed", "paid", False),
        ("captured", "paid", True),
        ("authorized", "attempted", False),
        ("created", "created", False),
        ("refunded", "paid", True),
        ("unknown", "unknown", False),
    )

    for payment_status, order_status, captured in cases:

        candidate = observation.model_copy(
            update={
                "payment_status": payment_status,
                "order_status": order_status,
                "payment_captured": captured,
            }
        )

        result = (
            recovery_outcome_tracking_service.build_outcome(
                request=request,
                execution=execution,
                observation=candidate,
            )
        )

        report.check(
            f"{payment_status}/{order_status}: "
            "execution classification preserved",
            result.outcome.outcome_status
            == RecoveryOutcomeStatus(
                execution.execution_status
            ),
        )

        report.check(
            f"{payment_status}/{order_status}: "
            "no false recovery attribution",
            result.outcome.reward is None
            and result.outcome.recovered_amount_paise == 0
            and result.outcome.learning_allowed is False
            and result.outcome.attribution_verified is False,
        )

        report.check(
            f"{payment_status}/{order_status}: "
            "observation state preserved",
            result.observation.payment_status
            == payment_status
            and result.observation.order_status
            == order_status,
        )

    invalid_values = (
        (
            "payment_id",
            "pay_controlled_mismatch",
        ),
        (
            "order_id",
            "order_controlled_mismatch",
        ),
        (
            "currency",
            "USD" if execution.currency != "USD" else "INR",
        ),
        (
            "observed_at",
            execution.created_at - timedelta(seconds=1),
        ),
    )

    for field, value in invalid_values:

        report.rejects(
            f"Observation mismatch rejected: {field}",
            lambda: (
                recovery_outcome_tracking_service.build_outcome(
                    request=request,
                    execution=execution,
                    observation=observation.model_copy(
                        update={
                            field: value,
                        }
                    ),
                )
            ),
            ResourceConflictError,
        )

    report.rejects(
        "Unsafe execution model copy rejected",
        lambda: (
            recovery_outcome_tracking_service.build_outcome(
                request=request,
                execution=execution.model_copy(
                    update={
                        "execution_authorized": True,
                    }
                ),
                observation=observation,
            )
        ),
        ValidationError,
    )


async def verify_database(report, payment_id):

    async with AsyncSessionLocal() as session:

        async with session.begin():

            print("\nDATABASE OUTCOME TRACKING")

            counts_before = await count_records(session)

            execution = (
                await recovery_execution_query_service.get_execution(
                    session,
                    payment_id=payment_id,
                )
            )

            request = RecoveryOutcomeRequest(
                payment_id=payment_id,
                decision_id=execution.decision_id,
                execution_id=execution.execution_id,
            )

            result = (
                await recovery_outcome_tracking_service.track(
                    session,
                    request=request,
                )
            )

            outcome = result.outcome

            report.check(
                "Stored recovery outcome available",
                isinstance(
                    result,
                    RecoveryOutcomeTrackingResult,
                ),
            )

            report.check(
                "Outcome payment identity preserved",
                outcome.payment_id == payment_id,
            )

            report.check(
                "Outcome decision identity preserved",
                outcome.decision_id == execution.decision_id,
            )

            report.check(
                "Outcome execution identity preserved",
                outcome.execution_id == execution.execution_id,
            )

            report.check(
                "Selected recovery action preserved",
                outcome.selected_action
                == execution.selected_action,
            )

            report.check(
                "Effective recovery action preserved",
                outcome.effective_action
                == execution.effective_action,
            )

            report.check(
                "Stored outcome classification correct",
                outcome.outcome_status
                == RecoveryOutcomeStatus(
                    execution.execution_status
                ),
            )

            report.check(
                "Outcome identifier is deterministic UUID",
                outcome.outcome_id.version == 5,
            )

            repeated = (
                await recovery_outcome_tracking_service.track(
                    session,
                    request=request,
                )
            )

            report.check(
                "Repeated tracking preserves outcome ID",
                repeated.outcome.outcome_id
                == outcome.outcome_id,
            )

            report.check(
                "Repeated tracking preserves classification",
                repeated.outcome.outcome_status
                == outcome.outcome_status,
            )

            report.check(
                "Repeated tracking does not assign reward",
                repeated.outcome.reward is None,
            )

            verify_safety(
                report,
                outcome,
            )

            verify_observation(
                report,
                result,
                execution,
            )

            verify_invalid_observations(
                report,
                result.observation,
            )

            verify_controlled_observations(
                report,
                request,
                execution,
                result.observation,
            )

            print("\nREQUEST IDENTITY VERIFICATION")

            for field in (
                "decision_id",
                "execution_id",
            ):

                invalid_request = request.model_copy(
                    update={
                        field: uuid4(),
                    }
                )

                await report.rejects_async(
                    f"Mismatched {field} rejected",
                    lambda: (
                        recovery_outcome_tracking_service.track(
                            session,
                            request=invalid_request,
                        )
                    ),
                    ResourceConflictError,
                )

            missing_request = request.model_copy(
                update={
                    "payment_id": (
                        f"pay_controlled_{uuid4().hex}"
                    ),
                }
            )

            await report.rejects_async(
                "Missing execution rejected",
                lambda: (
                    recovery_outcome_tracking_service.track(
                        session,
                        request=missing_request,
                    )
                ),
                ResourceNotFoundError,
            )

            await report.rejects_async(
                "Invalid payment identifier rejected",
                lambda: (
                    recovery_outcome_tracking_service.track(
                        session,
                        request=request.model_copy(
                            update={
                                "payment_id": "invalid",
                            }
                        ),
                    )
                ),
                ValidationError,
            )

            await report.rejects_async(
                "Unvalidated request dictionary rejected",
                lambda: (
                    recovery_outcome_tracking_service.track(
                        session,
                        request={},
                    )
                ),
                TypeError,
            )

            print("\nDATA PRESERVATION VERIFICATION")

            final_execution = (
                await recovery_execution_query_service.get_execution(
                    session,
                    payment_id=payment_id,
                )
            )

            report.check(
                "Original execution unchanged",
                final_execution == execution,
            )

            counts_after = await count_records(session)

            for table, count in counts_before.items():

                report.check(
                    f"Record count unchanged: {table}",
                    counts_after[table] == count,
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

            print("\nTRACKED RECOVERY OUTCOME")

            print(
                json.dumps(
                    result.model_dump(mode="json"),
                    indent=4,
                )
            )


async def run(report, payment_id):

    try:

        await verify_database(
            report,
            payment_id,
        )

    finally:

        await close_database_connection()


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--payment-id",
        default=DEFAULT_PAYMENT_ID,
    )

    args = parser.parse_args()

    report = Verification()

    try:

        asyncio.run(
            run(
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
            "Outcome tracking verification completed",
            False,
        )

    return report.summary()


if __name__ == "__main__":

    sys.exit(main())