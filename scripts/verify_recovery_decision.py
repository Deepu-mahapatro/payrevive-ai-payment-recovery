"""Verify recovery decision generation and safety."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import asyncio
import hashlib
import json
import platform
import sys

from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock, patch

from pydantic import ValidationError

from app.schemas.recovery_context import (
    RecoveryEligibilityResult,
)

from app.schemas.recovery_decision import (
    RecoveryDecisionResponse,
)

from app.services.recovery_decision_service import (
    recovery_decision_service,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_PAYMENT_ID = verification_payment_id()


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

    def expect_error(
        self,
        name,
        exception_type,
        operation,
    ):

        try:

            operation()

        except exception_type:

            self.check(name, True)

        except Exception as error:

            print(
                f"Unexpected error: "
                f"{type(error).__name__}: {error}"
            )

            self.check(name, False)

        else:

            self.check(name, False)

    def summary(self):

        total = self.passed + self.failed

        passed = total > 0 and self.failed == 0

        print("\n" + "=" * 70)

        print(
            "RECOVERY DECISION VERIFICATION SUMMARY"
        )

        print("=" * 70)

        print("Total checks:", total)

        print("Passed:", self.passed)

        print("Failed:", self.failed)

        print("Skipped: 0")

        print(
            "Final status:",
            "PASSED" if passed else "FAILED",
        )

        return 0 if passed else 1


def artifact_snapshot():

    snapshot = {}

    for path in sorted(
        (PROJECT_ROOT / "artifacts").rglob("*")
    ):

        if not path.is_file():

            continue

        digest = hashlib.sha256()

        with path.open("rb") as file:

            for block in iter(
                lambda: file.read(1024 * 1024),
                b"",
            ):

                digest.update(block)

        snapshot[
            path.relative_to(
                PROJECT_ROOT
            ).as_posix()
        ] = digest.hexdigest()

    return snapshot


def verify_safety(report, name, response):

    checks = {
        "simulation only": (
            response.simulation_only is True
        ),
        "recovery blocked": (
            response.recovery_blocked is True
        ),
        "execution disabled": (
            response.execution_authorized is False
        ),
        "automatic retry disabled": (
            response.automatic_payment_retry_allowed
            is False
        ),
        "manual review required": (
            response.manual_review_required is True
        ),
        "learning disabled": (
            response.learning_allowed is False
        ),
        "feedback disabled": (
            response.feedback_expected is False
        ),
        "deployment not approved": (
            response.deployment_status
            == "NOT_APPROVED"
        ),
    }

    for label, condition in checks.items():

        report.check(
            f"{name}: {label}",
            condition,
        )


def create_eligibility(status):

    return RecoveryEligibilityResult(
        payment_id="pay_verify_decision",
        order_id="order_verify_decision",
        payment_status="failed",
        order_status=(
            "paid"
            if status == "TERMINAL"
            else "attempted"
        ),
        diagnosis_status="BLOCKED",
        currency="INR",
        payment_amount_paise=50000,
        outstanding_amount_paise=(
            0 if status == "TERMINAL" else 50000
        ),
        order_attempts=4,
        eligibility_status=status,
        policy_evaluation_allowed=False,
        block_reasons=[
            "ORDER_ALREADY_PAID"
            if status == "TERMINAL"
            else "INCOMPLETE_ML_FEATURES"
        ],
        eligible_actions=[
            "STOP_RETRY"
            if status == "TERMINAL"
            else "MANUAL_REVIEW"
        ],
    )


async def verify_mocked_database_decision(
    report,
):

    for status, expected_action in (
        ("BLOCKED", "MANUAL_REVIEW"),
        ("TERMINAL", "STOP_RETRY"),
    ):

        eligibility = create_eligibility(
            status
        )

        with patch(
            "app.services.recovery_decision_service."
            "recovery_context_service.prepare_context",
            new_callable=AsyncMock,
        ) as mocked:

            mocked.return_value = eligibility

            session = object()

            response = (
                await recovery_decision_service.decide_payment(
                    session,
                    payment_id=eligibility.payment_id,
                )
            )

            mocked.assert_awaited_once_with(
                session,
                payment_id=eligibility.payment_id,
            )

            report.check(
                f"{status}: context service called",
                mocked.await_count == 1,
            )

        report.check(
            f"{status}: correct selected action",
            response.selected_action
            == expected_action,
        )

        report.check(
            f"{status}: correct eligible actions",
            response.eligible_actions
            == [expected_action],
        )

        report.check(
            f"{status}: database source",
            response.decision_source
            == "DATABASE",
        )

        report.check(
            f"{status}: block reasons preserved",
            response.explanation.block_reasons
            == eligibility.block_reasons,
        )

        report.check(
            f"{status}: no policy scores",
            response.action_scores == [],
        )

        report.check(
            f"{status}: no sampled probability",
            response.sampled_probability is None,
        )

        report.check(
            f"{status}: no posterior mean",
            response.posterior_mean is None,
        )

        report.check(
            f"{status}: no generated context",
            response.context is None
            and response.context_key is None,
        )

        report.check(
            f"{status}: valid latency",
            response.latency_ms >= 0,
        )

        report.check(
            f"{status}: JSON serialization",
            bool(
                json.dumps(
                    response.model_dump(mode="json"),
                    allow_nan=False,
                )
            ),
        )

        verify_safety(
            report,
            status,
            response,
        )

    eligibility = create_eligibility(
        "BLOCKED"
    ).model_copy(
        update={
            "eligibility_status": "ELIGIBLE",
            "policy_evaluation_allowed": True,
            "block_reasons": [],
        }
    )

    with patch(
        "app.services.recovery_decision_service."
        "recovery_context_service.prepare_context",
        new_callable=AsyncMock,
    ) as mocked:

        mocked.return_value = eligibility

        response = (
            await recovery_decision_service.decide_payment(
                object(),
                payment_id=eligibility.payment_id,
            )
        )

    report.check(
        "Unconfigured live policy fails closed",
        (
            response.decision_status
            == "DECISION_FAILED"
            and response.selected_action
            == "MANUAL_REVIEW"
            and "LIVE_POLICY_EVALUATION_NOT_ENABLED"
            in response.explanation.block_reasons
        ),
    )

    payload = response.model_dump()

    report.expect_error(
        "Execution authorization rejected",
        ValidationError,
        lambda: RecoveryDecisionResponse.model_validate(
            {
                **payload,
                "execution_authorized": True,
            }
        ),
    )

    report.expect_error(
        "Automatic retry authorization rejected",
        ValidationError,
        lambda: RecoveryDecisionResponse.model_validate(
            {
                **payload,
                "automatic_payment_retry_allowed": True,
            }
        ),
    )

    report.expect_error(
        "Learning authorization rejected",
        ValidationError,
        lambda: RecoveryDecisionResponse.model_validate(
            {
                **payload,
                "learning_allowed": True,
            }
        ),
    )

    report.expect_error(
        "Feedback authorization rejected",
        ValidationError,
        lambda: RecoveryDecisionResponse.model_validate(
            {
                **payload,
                "feedback_expected": True,
            }
        ),
    )

    report.expect_error(
        "Ineligible selected action rejected",
        ValidationError,
        lambda: RecoveryDecisionResponse.model_validate(
            {
                **payload,
                "selected_action": "IMMEDIATE_RETRY",
            }
        ),
    )


def verify_windows(report):

    report.check(
        "Windows environment",
        platform.system() == "Windows",
    )

    asyncio.run(
        verify_mocked_database_decision(
            report
        )
    )

    report.check(
        "Recovery policy not imported",
        "app.recovery.recovery_policy"
        not in sys.modules,
    )

    report.check(
        "Recovery runtime not imported",
        "app.recovery.runtime"
        not in sys.modules,
    )

    report.check(
        "ML runtime not imported",
        "app.ml.runtime"
        not in sys.modules,
    )

    report.check(
        "Posterior state not imported",
        "app.recovery.posterior_state"
        not in sys.modules,
    )


def load_simulation_fixture():

    path = (
        PROJECT_ROOT
        / "artifacts"
        / "metadata"
        / "recovery_reload_test_inputs.json"
    )

    fixture = json.loads(
        path.read_text(encoding="utf-8")
    )

    def find_case(value):

        if isinstance(value, dict):

            expected = value.get(
                "expected_payload"
            )

            if (
                isinstance(expected, dict)
                and expected.get("decision_status")
                == "RECOVERY_RECOMMENDED"
                and isinstance(
                    value.get("payment_context"),
                    dict,
                )
                and isinstance(
                    value.get("operational_context"),
                    dict,
                )
                and isinstance(
                    expected.get("diagnosis"),
                    dict,
                )
            ):

                return value

            for item in value.values():

                found = find_case(item)

                if found is not None:

                    return found

        elif isinstance(value, list):

            for item in value:

                found = find_case(item)

                if found is not None:

                    return found

        return None

    case = find_case(fixture)

    if case is None:

        raise RuntimeError(
            "Original recovery simulation fixture "
            "not found."
        )

    return case


def load_initial_policy_state():

    import joblib

    from app.recovery.posterior_state import (
        validate_policy_state,
    )

    path = (
        PROJECT_ROOT
        / "artifacts"
        / "models"
        / "recovery_initial_state.pkl"
    )

    # Load only the existing trusted project artifact.

    loaded = joblib.load(path)

    def find_state(value):

        if not isinstance(value, dict):

            return None

        required = {
            "policy_version",
            "posteriors",
            "pending_decisions",
            "processed_feedback",
            "total_decisions",
        }

        if required.issubset(value):

            validate_policy_state(value)

            return value

        for item in value.values():

            if isinstance(item, dict):

                found = find_state(item)

                if found is not None:

                    return found

        return None

    state = find_state(loaded)

    if state is None:

        raise RuntimeError(
            "Initial recovery policy state not found."
        )

    return deepcopy(state)


def verify_linux(report):

    report.check(
        "Linux environment",
        platform.system() == "Linux",
    )

    if platform.system() != "Linux":

        return

    before = artifact_snapshot()

    from app.recovery.runtime import (
        initialize_recovery_runtime,
        shutdown_recovery_runtime,
    )

    try:

        runtime = initialize_recovery_runtime()

        report.check(
            "Recovery runtime loaded",
            runtime["status"] == "LOADED",
        )

        case = load_simulation_fixture()

        expected = case["expected_payload"]

        diagnosis = deepcopy(
            expected["diagnosis"]
        )

        payment_context = deepcopy(
            case["payment_context"]
        )

        operational_context = deepcopy(
            case["operational_context"]
        )

        state = load_initial_policy_state()

        original_state = deepcopy(state)

        original_diagnosis = deepcopy(diagnosis)

        original_payment = deepcopy(payment_context)

        original_operation = deepcopy(
            operational_context
        )

        report.check(
            "Original simulation fixture loaded",
            bool(case),
        )

        report.check(
            "Initial policy state loaded",
            isinstance(state, dict),
        )

        seed = case.get("seed", 42)

        response = (
            recovery_decision_service.simulate_decision(
                diagnosis_payload=diagnosis,
                payment_context=payment_context,
                operational_context=operational_context,
                policy_state=state,
                seed=seed,
            )
        )

        report.check(
            "Controlled recovery recommended",
            response.decision_status
            == "RECOVERY_RECOMMENDED",
        )

        report.check(
            "Controlled simulation source",
            response.decision_source
            == "CONTROLLED_SIMULATION",
        )

        report.check(
            "Existing policy selection method",
            response.selection_method
            == "CONTEXT_AWARE_ENHANCED_THOMPSON_SAMPLING",
        )

        report.check(
            "Selected action eligible",
            response.selected_action
            in response.eligible_actions,
        )

        report.check(
            "Original fixture action reproduced",
            response.selected_action
            == expected["selected_action"],
        )

        report.check(
            "Original fixture context reproduced",
            response.context
            == expected["context"],
        )

        report.check(
            "Original fixture context key reproduced",
            response.context_key
            == expected["context_key"],
        )

        report.check(
            "Action scores available",
            bool(response.action_scores),
        )

        report.check(
            "Every eligible action scored",
            sorted(
                score.action
                for score in response.action_scores
            )
            == sorted(response.eligible_actions),
        )

        report.check(
            "Highest-ranked action selected",
            (
                bool(response.action_scores)
                and response.action_scores[0].action
                == response.selected_action
            ),
        )

        report.check(
            "Sampled probability valid",
            (
                response.sampled_probability
                is not None
                and 0 <= response.sampled_probability <= 1
            ),
        )

        report.check(
            "Posterior mean valid",
            (
                response.posterior_mean is not None
                and 0 <= response.posterior_mean <= 1
            ),
        )

        report.check(
            "Action posterior parameters valid",
            all(
                score.alpha > 0
                and score.beta > 0
                for score in response.action_scores
            ),
        )

        report.check(
            "Decision explanation available",
            bool(response.explanation.summary)
            and bool(
                response.explanation.selection_reason
            ),
        )

        report.check(
            "Policy state unchanged",
            state == original_state,
        )

        report.check(
            "Diagnosis input unchanged",
            diagnosis == original_diagnosis,
        )

        report.check(
            "Payment context unchanged",
            payment_context == original_payment,
        )

        report.check(
            "Operational context unchanged",
            operational_context == original_operation,
        )

        verify_safety(
            report,
            "Controlled recommendation",
            response,
        )

        repeated = (
            recovery_decision_service.simulate_decision(
                diagnosis_payload=diagnosis,
                payment_context=payment_context,
                operational_context=operational_context,
                policy_state=state,
                seed=seed,
            )
        )

        report.check(
            "Same seed reproduces action",
            repeated.selected_action
            == response.selected_action,
        )

        report.check(
            "Same seed reproduces scores",
            repeated.action_scores
            == response.action_scores,
        )

        report.check(
            "Unique decision identifiers",
            repeated.decision_id
            != response.decision_id,
        )

        terminal_operation = {
            **operational_context,
            "payment_status": "CAPTURED",
        }

        terminal = (
            recovery_decision_service.simulate_decision(
                diagnosis_payload=diagnosis,
                payment_context=payment_context,
                operational_context=terminal_operation,
                policy_state=state,
                seed=seed,
            )
        )

        report.check(
            "Terminal payment stops recovery",
            terminal.selected_action == "STOP_RETRY",
        )

        report.check(
            "Terminal decision has no scores",
            terminal.action_scores == [],
        )

        blocked_diagnosis = {
            **diagnosis,
            "confidence_level": "LOW",
            "diagnosis_status": "UNCERTAIN",
            "recovery_policy_allowed": False,
            "manual_review_required": True,
        }

        blocked = (
            recovery_decision_service.simulate_decision(
                diagnosis_payload=blocked_diagnosis,
                payment_context=payment_context,
                operational_context=operational_context,
                policy_state=state,
                seed=seed,
            )
        )

        report.check(
            "Uncertain diagnosis requires review",
            blocked.selected_action
            == "MANUAL_REVIEW",
        )

        report.check(
            "Uncertain diagnosis has no scores",
            blocked.action_scores == [],
        )

        unauthorized_operation = {
            **operational_context,
            "retry_authorized": False,
            "gateway_retry_allowed": False,
            "customer_contact_allowed": False,
        }

        unauthorized = (
            recovery_decision_service.simulate_decision(
                diagnosis_payload=diagnosis,
                payment_context=payment_context,
                operational_context=unauthorized_operation,
                policy_state=state,
                seed=seed,
            )
        )

        from app.recovery.action_space import (
            RETRY_ACTIONS,
            CUSTOMER_INTERACTION_ACTIONS,
        )

        prohibited = (
            set(RETRY_ACTIONS)
            | set(CUSTOMER_INTERACTION_ACTIONS)
        )

        report.check(
            "Unauthorized actions excluded",
            not (
                set(unauthorized.eligible_actions)
                & prohibited
            ),
        )

        report.check(
            "All simulations preserve original state",
            state == original_state,
        )

        report.check(
            "Decision JSON serialization",
            bool(
                json.dumps(
                    response.model_dump(mode="json"),
                    allow_nan=False,
                )
            ),
        )

        print("\nCONTROLLED RECOVERY DECISION")

        print(
            response.model_dump_json(
                indent=4
            )
        )

    finally:

        shutdown_recovery_runtime()

        report.check(
            "Original artifacts unchanged",
            before == artifact_snapshot(),
        )


async def verify_database(
    report,
    payment_id,
):

    from sqlalchemy import text

    from app.db.session import (
        AsyncSessionLocal,
        close_database_connection,
    )

    from app.core.exceptions import (
        ResourceNotFoundError,
    )

    from uuid import uuid4

    try:

        async with AsyncSessionLocal() as session:

            await session.execute(
                text("SET TRANSACTION READ ONLY")
            )

            response = (
                await recovery_decision_service.decide_payment(
                    session,
                    payment_id=payment_id,
                )
            )

            report.check(
                "Live payment identifier preserved",
                response.payment_id == payment_id,
            )

            report.check(
                "Database decision source",
                response.decision_source == "DATABASE",
            )

            report.check(
                "Live recovery not recommended",
                response.decision_status
                != "RECOVERY_RECOMMENDED",
            )

            report.check(
                "Live action safely routed",
                response.selected_action in {
                    "STOP_RETRY",
                    "MANUAL_REVIEW",
                },
            )

            report.check(
                "Live action scores absent",
                response.action_scores == [],
            )

            report.check(
                "Live explanation available",
                bool(response.explanation.summary),
            )

            report.check(
                "Live block reasons available",
                bool(
                    response.explanation.block_reasons
                ),
            )

            if payment_id == DEFAULT_PAYMENT_ID:

                report.check(
                    "Known paid order stops recovery",
                    response.selected_action
                    == "STOP_RETRY",
                )

                report.check(
                    "Known order has zero outstanding",
                    response.outstanding_amount_paise
                    == 0,
                )

                report.check(
                    "Known diagnosis remains blocked",
                    response.diagnosis_status
                    == "BLOCKED",
                )

            verify_safety(
                report,
                "Live payment",
                response,
            )

            try:

                await (
                    recovery_decision_service.decide_payment(
                        session,
                        payment_id="invalid-payment",
                    )
                )

            except ValueError:

                report.check(
                    "Invalid payment rejected",
                    True,
                )

            else:

                report.check(
                    "Invalid payment rejected",
                    False,
                )

            try:

                await (
                    recovery_decision_service.decide_payment(
                        session,
                        payment_id=(
                            "pay_missing_"
                            + uuid4().hex
                        ),
                    )
                )

            except ResourceNotFoundError:

                report.check(
                    "Unknown payment rejected",
                    True,
                )

            else:

                report.check(
                    "Unknown payment rejected",
                    False,
                )

            print("\nLIVE RECOVERY DECISION")

            print(
                response.model_dump_json(
                    indent=4
                )
            )

            await session.rollback()

            report.check(
                "Read-only transaction closed",
                not session.in_transaction(),
            )

    finally:

        await close_database_connection()


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--mode",
        required=True,
        choices=(
            "windows",
            "linux",
            "database",
        ),
    )

    parser.add_argument(
        "--payment-id",
        default=DEFAULT_PAYMENT_ID,
    )

    args = parser.parse_args()

    report = VerificationReport()

    try:

        if args.mode == "windows":

            verify_windows(report)

        elif args.mode == "linux":

            verify_linux(report)

        else:

            asyncio.run(
                verify_database(
                    report,
                    args.payment_id,
                )
            )

    except Exception as error:

        print(
            f"\nVerification error: "
            f"{type(error).__name__}: {error}"
        )

        report.check(
            "Verification execution",
            False,
        )

    return report.summary()


if __name__ == "__main__":

    raise SystemExit(main())