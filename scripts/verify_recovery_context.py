"""Verify recovery context and eligibility integration."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import asyncio
import hashlib
import json
import math
import platform
import sys

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from pydantic import ValidationError

from app.schemas.recovery_context import (
    RecoveryOperationalContext,
    RecoveryPaymentContext,
)

from app.recovery.eligibility import (
    REQUIRED_FEATURES,
    evaluate_recovery_eligibility,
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

        print("\n" + "=" * 70)

        print(
            "RECOVERY CONTEXT VERIFICATION SUMMARY"
        )

        print("=" * 70)

        print("Total checks:", total)

        print("Passed:", self.passed)

        print("Failed:", self.failed)

        print("Skipped: 0")

        passed = (
            total > 0
            and self.failed == 0
        )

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


def verify_safety(
    report,
    name,
    result,
):

    report.check(
        f"{name}: execution safety preserved",
        (
            result.simulation_only is True
            and result.recovery_blocked is True
            and result.execution_authorized is False
            and result.automatic_payment_retry_allowed
            is False
            and result.manual_review_required is True
            and result.deployment_status
            == "NOT_APPROVED"
        ),
    )


def create_payment_order():

    order = SimpleNamespace(
        id=uuid4(),
        razorpay_order_id="order_verify_context",
        amount=50000,
        amount_paid=0,
        amount_due=50000,
        currency="INR",
        status="attempted",
        attempts=4,
    )

    payment = SimpleNamespace(
        id=uuid4(),
        razorpay_payment_id="pay_verify_context",
        order_id=order.id,
        amount=50000,
        currency="INR",
        method="upi",
        status="failed",
        captured=False,
        error_source="gateway",
        error_step="payment_authorization",
        error_reason="timeout",
    )

    return payment, order

def controlled_features():
    """Load the original controlled integration features."""

    fixture_path = (
        PROJECT_ROOT
        / "artifacts"
        / "metadata"
        / "recovery_reload_test_inputs.json"
    )

    if not fixture_path.is_file():
        raise FileNotFoundError(
            f"Recovery fixture not found: {fixture_path}"
        )

    fixture = json.loads(
        fixture_path.read_text(encoding="utf-8")
    )

    required_features = set(REQUIRED_FEATURES)

    def find_features(value):

        if isinstance(value, dict):

            if required_features.issubset(value):

                features = {
                    name: value[name]
                    for name in REQUIRED_FEATURES
                }

                if all(
                    item is not None
                    for item in features.values()
                ):
                    return features

            for item in value.values():

                found = find_features(item)

                if found is not None:
                    return found

        elif isinstance(value, list):

            for item in value:

                found = find_features(item)

                if found is not None:
                    return found

        return None

    features = find_features(fixture)

    if features is None:
        raise RuntimeError(
            "Complete ML features were not found "
            "in the original recovery fixture."
        )

    print("\nCONTROLLED INPUT FEATURES")

    print(
        json.dumps(
            features,
            indent=4,
            allow_nan=False,
        )
    )

    return features


def verify_schemas(report):

    operation = RecoveryOperationalContext()

    report.check(
        "Unknown recovery attempt remains null",
        operation.attempt_number is None,
    )

    report.check(
        "Previous attempt defaults unresolved",
        operation.previous_attempt_resolved is False,
    )

    report.check(
        "Retry authorization defaults denied",
        operation.retry_authorized is False,
    )

    report.check(
        "Gateway authorization defaults denied",
        operation.gateway_retry_allowed is False,
    )

    report.check(
        "Bank availability defaults unverified",
        operation.bank_available is False,
    )

    report.check(
        "Customer contact defaults denied",
        operation.customer_contact_allowed is False,
    )

    report.expect_error(
        "Zero attempt rejected",
        ValidationError,
        lambda: RecoveryOperationalContext(
            attempt_number=0
        ),
    )

    report.expect_error(
        "Negative attempt rejected",
        ValidationError,
        lambda: RecoveryOperationalContext(
            attempt_number=-1
        ),
    )

    report.expect_error(
        "Boolean attempt rejected",
        ValidationError,
        lambda: RecoveryOperationalContext(
            attempt_number=True
        ),
    )

    report.expect_error(
        "String authorization rejected",
        ValidationError,
        lambda: RecoveryOperationalContext(
            retry_authorized="true"
        ),
    )

    report.expect_error(
        "Unexpected operational field rejected",
        ValidationError,
        lambda: RecoveryOperationalContext(
            execution_authorized=True
        ),
    )

    context = {
        "predicted_cause": "AUTH_TIMEOUT",
        "payment_method": "upi",
        "amount": 500.0,
        "bank_success_rate_1h": 0.75,
        "customer_success_rate_30d": 0.90,
        "attempt_number": 1,
    }

    report.check(
        "Valid payment context accepted",
        RecoveryPaymentContext(
            **context
        ).amount == 500.0,
    )

    for name, field, value in (
        (
            "Negative amount rejected",
            "amount",
            -1.0,
        ),
        (
            "Infinite amount rejected",
            "amount",
            math.inf,
        ),
        (
            "NaN reliability rejected",
            "bank_success_rate_1h",
            math.nan,
        ),
        (
            "Excessive reliability rejected",
            "customer_success_rate_30d",
            1.1,
        ),
    ):

        invalid = {
            **context,
            field: value,
        }

        report.expect_error(
            name,
            ValidationError,
            lambda: RecoveryPaymentContext(
                **invalid
            ),
        )


def verify_blocked_contexts(report):

    payment, order = create_payment_order()

    result = evaluate_recovery_eligibility(
        payment=payment,
        order=order,
        prediction=None,
    )

    report.check(
        "Missing diagnosis blocks eligibility",
        result.eligibility_status == "BLOCKED",
    )

    report.check(
        "Missing diagnosis reason available",
        "DIAGNOSIS_NOT_AVAILABLE"
        in result.block_reasons,
    )

    report.check(
        "Order attempts not used as recovery attempts",
        (
            result.order_attempts == 4
            and result.recovery_attempt_number is None
        ),
    )

    report.check(
        "Missing recovery attempt blocks eligibility",
        "RECOVERY_ATTEMPT_NUMBER_UNVERIFIED"
        in result.block_reasons,
    )

    report.check(
        "Unresolved attempt blocks eligibility",
        "PREVIOUS_ATTEMPT_UNRESOLVED"
        in result.block_reasons,
    )

    report.check(
        "Blocked context cannot enter policy",
        result.policy_evaluation_allowed is False,
    )

    report.check(
        "Blocked context has no generated key",
        result.context_key is None,
    )

    verify_safety(
        report,
        "Missing diagnosis",
        result,
    )

    scenarios = (
        (
            "Captured payment",
            "payment",
            "status",
            "captured",
            "TERMINAL_PAYMENT",
            "TERMINAL",
        ),
        (
            "Refunded payment",
            "payment",
            "status",
            "refunded",
            "TERMINAL_PAYMENT",
            "TERMINAL",
        ),
        (
            "Authorized payment",
            "payment",
            "status",
            "authorized",
            "PAYMENT_FAILURE_NOT_CONFIRMED",
            "BLOCKED",
        ),
        (
            "Paid order",
            "order",
            "status",
            "paid",
            "ORDER_ALREADY_PAID",
            "TERMINAL",
        ),
        (
            "Unsupported currency",
            "payment",
            "currency",
            "USD",
            "UNSUPPORTED_CURRENCY",
            "BLOCKED",
        ),
        (
            "Unsupported payment method",
            "payment",
            "method",
            "unknown",
            "UNSUPPORTED_PAYMENT_METHOD",
            "BLOCKED",
        ),
        (
            "Mismatched outstanding amount",
            "payment",
            "amount",
            10000,
            "PAYMENT_OUTSTANDING_AMOUNT_MISMATCH",
            "BLOCKED",
        ),
        (
            "Mismatched order identity",
            "payment",
            "order_id",
            uuid4(),
            "PAYMENT_ORDER_MISMATCH",
            "BLOCKED",
        ),
        (
            "Invalid order amount",
            "order",
            "amount_due",
            -1,
            "INVALID_ORDER_AMOUNT",
            "BLOCKED",
        ),
    )

    for (
        name,
        target,
        field,
        value,
        reason,
        expected_status,
    ) in scenarios:

        current_payment = deepcopy(payment)

        current_order = deepcopy(order)

        target_object = (
            current_payment
            if target == "payment"
            else current_order
        )

        setattr(
            target_object,
            field,
            value,
        )

        result = evaluate_recovery_eligibility(
            payment=current_payment,
            order=current_order,
            prediction=None,
        )

        report.check(
            name,
            (
                result.eligibility_status
                == expected_status
                and reason in result.block_reasons
                and result.policy_evaluation_allowed
                is False
            ),
        )

    paid_order = deepcopy(order)

    paid_order.amount_paid = 50000

    paid_order.amount_due = 0

    paid_order.status = "paid"

    result = evaluate_recovery_eligibility(
        payment=payment,
        order=paid_order,
        prediction=None,
    )

    report.check(
        "Zero outstanding amount stops recovery",
        (
            result.eligibility_status == "TERMINAL"
            and result.eligible_actions == ["STOP_RETRY"]
            and "NO_OUTSTANDING_ORDER_AMOUNT"
            in result.block_reasons
        ),
    )

    result = evaluate_recovery_eligibility(
        payment=payment,
        order=None,
        prediction=None,
    )

    report.check(
        "Missing order blocks recovery",
        "ORDER_NOT_AVAILABLE"
        in result.block_reasons,
    )


def verify_windows(report):

    report.check(
        "Windows environment",
        platform.system() == "Windows",
    )

    verify_schemas(report)

    verify_blocked_contexts(report)

    from app.services.recovery_context_service import (
        recovery_context_service,
    )

    report.check(
        "Context service import successful",
        recovery_context_service is not None,
    )

    report.check(
        "ML runtime not imported",
        "app.ml.runtime" not in sys.modules,
    )

    report.check(
        "Recovery pipeline not imported",
        "app.recovery.recovery_pipeline"
        not in sys.modules,
    )

    report.check(
        "Recovery policy loader not imported",
        "app.recovery.policy_loader"
        not in sys.modules,
    )

def create_controlled_prediction(payment):
    """Generate and validate a controlled ML prediction."""

    from app.services.diagnosis_service import (
        diagnosis_service,
    )

    from app.ml.runtime import (
        initialize_ml_runtime,
    )

    from app.ml.model_registry import (
        get_model_registry,
    )

    initialize_ml_runtime()

    features = controlled_features()

    result = diagnosis_service.diagnose_features(
        payment_id=payment.razorpay_payment_id,
        features=features,
        top_features=5,
    ).to_dict()

    diagnosis = result.get("diagnosis")

    print("\nCONTROLLED DIAGNOSIS SUMMARY")

    print(
        "Diagnosis status:",
        result.get("diagnosis_status"),
    )

    print(
        "Block reasons:",
        result.get("block_reasons"),
    )

    print(
        "Compatibility:",
        json.dumps(
            result.get("compatibility"),
            indent=4,
            default=str,
        ),
    )

    if isinstance(diagnosis, dict):

        print(
            "Predicted cause:",
            diagnosis.get("predicted_cause"),
        )

        print(
            "Confidence:",
            diagnosis.get("confidence"),
        )

        print(
            "Confidence level:",
            diagnosis.get("confidence_level"),
        )

        print(
            "Normalized entropy:",
            diagnosis.get("normalized_entropy"),
        )

        print(
            "Probability margin:",
            diagnosis.get("probability_margin"),
        )

        print(
            "Explanation status:",
            diagnosis.get("explanation_status"),
        )

        print(
            "Fallback reason:",
            diagnosis.get("fallback_reason"),
        )

    if (
        result.get("diagnosis_status") != "ACCEPTED"
        or not isinstance(diagnosis, dict)
    ):

        print("\nCOMPLETE DIAGNOSIS FAILURE")

        print(
            json.dumps(
                result,
                indent=4,
                default=str,
            )
        )

        raise RuntimeError(
            "Controlled diagnosis is not accepted. "
            f"Status: {result.get('diagnosis_status')}. "
            f"Reasons: {result.get('block_reasons')}."
        )

    if diagnosis.get("confidence_level") != "HIGH":

        raise RuntimeError(
            "Controlled diagnosis does not have "
            "verified high confidence."
        )

    if diagnosis.get("recovery_policy_allowed") is not True:

        raise RuntimeError(
            "Recovery policy evaluation is not allowed."
        )

    if diagnosis.get("explanation_status") != "AVAILABLE":

        raise RuntimeError(
            "Controlled diagnosis explanation unavailable."
        )

    if not isinstance(
        diagnosis.get("explanation"),
        dict,
    ):

        raise RuntimeError(
            "Controlled diagnosis explanation invalid."
        )

    if (
        result.get("recovery_blocked") is not True
        or result.get(
            "automatic_payment_retry_allowed"
        ) is not False
        or result.get(
            "manual_review_required"
        ) is not True
        or diagnosis.get(
            "automatic_payment_retry_allowed"
        ) is not False
    ):

        raise RuntimeError(
            "Controlled diagnosis safety flags invalid."
        )

    artifacts = (
        get_model_registry().get_artifacts()
    )

    calibration_version = (
        artifacts.calibration_config.get(
            "calibration_version"
        )
    )

    if (
        not isinstance(calibration_version, str)
        or not calibration_version.strip()
    ):

        raise RuntimeError(
            "Calibration version unavailable."
        )

    # Keep the synthetic payment consistent with the fixture.

    payment.method = features["payment_method"]

    payment.error_source = features["error_source"]

    payment.error_step = features["error_step"]

    payment.error_reason = features["error_reason"]

    return SimpleNamespace(
        id=uuid4(),
        payment_id=payment.id,
        diagnosis_status=result["diagnosis_status"],
        predicted_cause=diagnosis["predicted_cause"],
        confidence=diagnosis["confidence"],
        confidence_level=diagnosis["confidence_level"],
        class_probabilities=diagnosis["probabilities"],
        normalized_entropy=diagnosis[
            "normalized_entropy"
        ],
        probability_margin=diagnosis[
            "probability_margin"
        ],
        model_version=diagnosis["model_version"],
        calibration_version=calibration_version,
        calibration_method=diagnosis[
            "calibration_method"
        ],
        input_features=features,
        compatibility=result["compatibility"],
        diagnosis_payload=diagnosis,
        explanation=diagnosis["explanation"],
        recovery_blocked=result["recovery_blocked"],
        automatic_payment_retry_allowed=result[
            "automatic_payment_retry_allowed"
        ],
        manual_review_required=result[
            "manual_review_required"
        ],
    )

def verify_linux(report):

    report.check(
        "Linux environment",
        platform.system() == "Linux",
    )

    if platform.system() != "Linux":

        return

    verify_schemas(report)

    verify_blocked_contexts(report)

    before = artifact_snapshot()

    from app.recovery.runtime import (
        initialize_recovery_runtime,
        shutdown_recovery_runtime,
    )

    from app.ml.runtime import (
        shutdown_ml_runtime,
    )

    try:

        status = initialize_recovery_runtime()

        report.check(
            "Recovery runtime loaded",
            status["status"] == "LOADED",
        )

        payment, order = create_payment_order()

        prediction = create_controlled_prediction(
            payment
        )

        report.check(
            "Controlled diagnosis accepted",
            prediction.diagnosis_status == "ACCEPTED",
        )

        report.check(
            "Controlled diagnosis high confidence",
            prediction.confidence_level == "HIGH",
        )

        report.check(
            "All fourteen features available",
            set(prediction.input_features)
            == set(REQUIRED_FEATURES),
        )

        operation = RecoveryOperationalContext(
            attempt_number=1,
            previous_attempt_resolved=True,
        )

        result = evaluate_recovery_eligibility(
            payment=payment,
            order=order,
            prediction=prediction,
            operation=operation,
        )

        report.check(
            "Valid recovery context generated",
            result.payment_context is not None,
        )

        report.check(
            "Six context dimensions generated",
            (
                result.context is not None
                and len(result.context) == 6
            ),
        )

        report.check(
            "Context key generated",
            (
                result.context_key is not None
                and len(
                    json.loads(result.context_key)
                ) == 6
            ),
        )

        report.check(
            "Paise converted to rupees",
            (
                result.payment_context is not None
                and result.payment_context.amount
                == 500.0
            ),
        )

        report.check(
            "Verified recovery attempt retained",
            result.recovery_attempt_number == 1,
        )

        report.check(
            "Correct amount bucket",
            (
                result.context is not None
                and result.context["amount_bucket"]
                == "LOW"
            ),
        )

        report.check(
            "Correct bank reliability bucket",
            (
                result.context is not None
                and result.context["bank_reliability"]
                == "MEDIUM"
            ),
        )

        report.check(
            "Correct customer reliability bucket",
            (
                result.context is not None
                and result.context[
                    "customer_reliability"
                ] == "HIGH"
            ),
        )

        report.check(
            "Correct recovery attempt bucket",
            (
                result.context is not None
                and result.context["attempt_bucket"]
                == "FIRST"
            ),
        )

        report.check(
            "Confidence provenance attached",
            (
                result.diagnosis_payload is not None
                and result.diagnosis_payload[
                    "confidence_source"
                ] == "CALIBRATED_MODEL_PIPELINE"
                and result.diagnosis_payload[
                    "confidence_verified"
                ] is True
            ),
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
                set(result.eligible_actions)
                & prohibited
            ),
        )

        verify_safety(
            report,
            "Controlled context",
            result,
        )

        forced_operation = (
            RecoveryOperationalContext(
                attempt_number=1,
                previous_attempt_resolved=True,
                retry_authorized=True,
                gateway_retry_allowed=True,
                customer_contact_allowed=True,
                bank_available=True,
            )
        )

        forced_result = (
            evaluate_recovery_eligibility(
                payment=payment,
                order=order,
                prediction=prediction,
                operation=forced_operation,
            )
        )

        report.check(
            "Caller cannot enable live authorization",
            (
                forced_result.operational_context
                is not None
                and forced_result.operational_context[
                    "retry_authorized"
                ] is False
                and forced_result.operational_context[
                    "gateway_retry_allowed"
                ] is False
                and forced_result.operational_context[
                    "customer_contact_allowed"
                ] is False
            ),
        )

        report.check(
            "Forced authorization actions excluded",
            not (
                set(forced_result.eligible_actions)
                & prohibited
            ),
        )

        mutations = (
            (
                "Low confidence blocked",
                "confidence_level",
                "LOW",
                "HIGH_CONFIDENCE_REQUIRED",
            ),
            (
                "Uncertain diagnosis blocked",
                "diagnosis_status",
                "UNCERTAIN",
                "DIAGNOSIS_NOT_ACCEPTED",
            ),
            (
                "Invalid model version blocked",
                "model_version",
                "0.0.0",
                "MODEL_VERSION_MISMATCH",
            ),
            (
                "Invalid calibration version blocked",
                "calibration_version",
                "0.0.0",
                "CALIBRATION_VERSION_MISMATCH",
            ),
            (
                "Missing explanation blocked",
                "explanation",
                None,
                "EXPLANATION_NOT_VERIFIED",
            ),
            (
                "Invalid probabilities blocked",
                "class_probabilities",
                {},
                "INVALID_CLASS_PROBABILITIES",
            ),
            (
                "Missing compatibility blocked",
                "compatibility",
                None,
                "ML_COMPATIBILITY_NOT_CONFIRMED",
            ),
            (
                "Unsafe retry flag blocked",
                "automatic_payment_retry_allowed",
                True,
                "INVALID_DIAGNOSIS_SAFETY_FLAGS",
            ),
            (
                "Wrong prediction identity blocked",
                "payment_id",
                uuid4(),
                "DIAGNOSIS_PAYMENT_MISMATCH",
            ),
        )

        for name, field, value, reason in mutations:

            invalid = deepcopy(prediction)

            setattr(
                invalid,
                field,
                value,
            )

            invalid_result = (
                evaluate_recovery_eligibility(
                    payment=payment,
                    order=order,
                    prediction=invalid,
                    operation=operation,
                )
            )

            report.check(
                name,
                (
                    reason in invalid_result.block_reasons
                    and invalid_result.eligibility_status
                    == "BLOCKED"
                    and invalid_result.policy_evaluation_allowed
                    is False
                ),
            )

        incomplete = deepcopy(prediction)

        incomplete.input_features[
            "customer_success_rate_30d"
        ] = None

        result_incomplete = (
            evaluate_recovery_eligibility(
                payment=payment,
                order=order,
                prediction=incomplete,
                operation=operation,
            )
        )

        report.check(
            "Missing reliability feature blocked",
            "INCOMPLETE_ML_FEATURES"
            in result_incomplete.block_reasons,
        )

        report.check(
            "Context result JSON serializable",
            bool(
                json.dumps(
                    result.model_dump(mode="json"),
                    allow_nan=False,
                )
            ),
        )

        print("\nCONTROLLED CONTEXT RESULT")

        print(
            json.dumps(
                result.model_dump(
                    mode="json",
                    exclude={
                        "diagnosis_payload",
                    },
                ),
                indent=4,
                allow_nan=False,
            )
        )

    finally:

        shutdown_recovery_runtime()

        shutdown_ml_runtime()

        report.check(
            "Original artifacts unchanged",
            before == artifact_snapshot(),
        )


async def verify_database(
    report,
    payment_id,
):

    from sqlalchemy import select

    from app.db.models import (
        Payment,
        Order,
        Prediction,
    )

    from app.db.session import (
        AsyncSessionLocal,
        close_database_connection,
    )

    from app.core.exceptions import (
        ResourceNotFoundError,
    )

    from app.services.recovery_context_service import (
        recovery_context_service,
    )

    try:

        async with AsyncSessionLocal() as session:

            # Restrict this transaction to database reads.

            from sqlalchemy import text

            await session.execute(
                text(
                    "SET TRANSACTION READ ONLY"
                )
            )

            statement = (
                select(
                    Payment,
                    Order,
                    Prediction,
                )
                .select_from(Payment)
                .outerjoin(
                    Order,
                    Payment.order_id == Order.id,
                )
                .outerjoin(
                    Prediction,
                    Prediction.payment_id == Payment.id,
                )
                .where(
                    Payment.razorpay_payment_id
                    == payment_id
                )
            )

            row = (
                await session.execute(statement)
            ).one_or_none()

            report.check(
                "Live payment exists",
                row is not None,
            )

            if row is None:

                return

            payment, order, prediction = row

            report.check(
                "Live order exists",
                order is not None,
            )

            report.check(
                "Stored diagnosis exists",
                prediction is not None,
            )

            result = (
                await recovery_context_service.prepare_context(
                    session,
                    payment_id=payment_id,
                )
            )

            report.check(
                "Correct payment identifier",
                result.payment_id == payment_id,
            )

            report.check(
                "Live payment amount preserved",
                result.payment_amount_paise
                == payment.amount,
            )

            report.check(
                "Outstanding amount preserved",
                (
                    order is not None
                    and result.outstanding_amount_paise
                    == order.amount_due
                ),
            )

            report.check(
                "Live diagnosis status preserved",
                (
                    prediction is not None
                    and result.diagnosis_status
                    == prediction.diagnosis_status
                ),
            )

            report.check(
                "Live recovery attempt not fabricated",
                result.recovery_attempt_number is None,
            )

            report.check(
                "Live policy evaluation blocked",
                result.policy_evaluation_allowed is False,
            )

            report.check(
                "Live eligibility blocked or terminal",
                result.eligibility_status in {
                    "BLOCKED",
                    "TERMINAL",
                },
            )

            report.check(
                "Live block reasons available",
                bool(result.block_reasons),
            )

            report.check(
                "Live context not fabricated",
                result.context_key is None,
            )

            verify_safety(
                report,
                "Live payment",
                result,
            )

            if payment_id == DEFAULT_PAYMENT_ID:

                report.check(
                    "Known payment diagnosis blocked",
                    result.diagnosis_status == "BLOCKED",
                )

                report.check(
                    "Known order already paid",
                    "ORDER_ALREADY_PAID"
                    in result.block_reasons,
                )

                report.check(
                    "Known order has no outstanding amount",
                    "NO_OUTSTANDING_ORDER_AMOUNT"
                    in result.block_reasons,
                )

                report.check(
                    "Known payment routed to stop retry",
                    result.eligible_actions == [
                        "STOP_RETRY"
                    ],
                )

            try:

                await (
                    recovery_context_service.prepare_context(
                        session,
                        payment_id="invalid-payment",
                    )
                )

            except ValueError:

                report.check(
                    "Invalid payment identifier rejected",
                    True,
                )

            else:

                report.check(
                    "Invalid payment identifier rejected",
                    False,
                )

            try:

                await (
                    recovery_context_service.prepare_context(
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

            report.check(
                "Live result JSON serializable",
                bool(
                    json.dumps(
                        result.model_dump(mode="json"),
                        allow_nan=False,
                    )
                ),
            )

            print("\nLIVE PAYMENT ELIGIBILITY")

            print(
                result.model_dump_json(
                    indent=4
                )
            )

            await session.rollback()

            report.check(
                "Read-only verification transaction closed",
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