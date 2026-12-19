"""Verify ML integration, infrastructure and recovery safety."""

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

from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen
from unittest.mock import AsyncMock, patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]

PAYMENT_ID = verification_payment_id()

TASK_ID = "2c02bd2c-5cae-464b-88c0-63082aafb315"

PREDICTION_ID = "8911198b-a050-4ec4-adf8-2c3718e6c53e"

EXPECTED_CLASSES = {
    "AUTH_TIMEOUT",
    "BANK_DOWNTIME",
    "INSUFFICIENT_FUNDS",
    "MERCHANT_ERROR",
    "NETWORK_TRANSIENT",
    "PERMANENT_DECLINE",
    "WRONG_CREDENTIALS",
}

SUCCESSFUL_STATUSES = {
    "ACCEPTED",
    "UNCERTAIN",
    "REQUIRES_VERIFICATION",
}

EXPECTED_ROUTES = {
    "/api/v1/diagnosis/health",
    "/api/v1/diagnosis/predictions",
    "/api/v1/diagnosis/{payment_id}",
    "/api/v1/diagnosis/{payment_id}/explanation",
}

PROTECTED_MODULES = (
    "app.ml.runtime",
    "app.ml.model_loader",
    "app.ml.model_registry",
    "app.ml.classifier",
    "app.ml.calibration",
    "app.ml.explainability",
    "app.services.diagnosis_service",
)

CONTROLLED_PAYMENT_IDS = (
    "pay_verify_incomplete",
    "pay_verify_controlled",
)


class VerificationReport:

    def __init__(self):
        self.passed = 0
        self.failed = 0
        self.skipped = 0

    def check(self, name, condition, detail=None):

        if condition:
            self.passed += 1
            status = "PASSED"
        else:
            self.failed += 1
            status = "FAILED"

        message = f"[{status}] {name}"

        if detail is not None:
            message += f" | {detail}"

        print(message)

        return bool(condition)

    def skip(self, name, reason):

        self.skipped += 1

        print(f"[SKIPPED] {name} | {reason}")

    def summary(self):

        total = self.passed + self.failed + self.skipped

        print()
        print("=" * 72)
        print("VERIFICATION SUMMARY")
        print("=" * 72)

        print("Total checks:", total)
        print("Passed:", self.passed)
        print("Failed:", self.failed)
        print("Skipped:", self.skipped)

        if self.failed:
            print("Final status: FAILED")
            return 1

        if self.skipped:
            print("Final status: INCOMPLETE")
            return 1

        print("Final status: PASSED")

        return 0


def section(name):

    print()
    print("=" * 72)
    print(name)
    print("=" * 72)


def run_group(report, name, function):

    section(name)

    try:
        function()

    except Exception as error:

        report.check(
            name,
            False,
            f"{type(error).__name__}: {error}",
        )


def verify_safety(report, payload, prefix):

    report.check(
        f"{prefix}: recovery blocked",
        payload.get("recovery_blocked") is True,
    )

    report.check(
        f"{prefix}: automatic retry disabled",
        payload.get(
            "automatic_payment_retry_allowed"
        ) is False,
    )

    report.check(
        f"{prefix}: manual review required",
        payload.get("manual_review_required") is True,
    )


def artifact_snapshot():

    root = PROJECT_ROOT / "artifacts"

    if not root.is_dir():
        raise FileNotFoundError(
            "Artifact directory not found"
        )

    snapshot = {}

    for path in sorted(root.rglob("*")):

        if not path.is_file():
            continue

        digest = hashlib.sha256()

        with path.open("rb") as file:

            for chunk in iter(
                lambda: file.read(1024 * 1024),
                b"",
            ):
                digest.update(chunk)

        relative_path = str(
            path.relative_to(PROJECT_ROOT)
        )

        snapshot[relative_path] = digest.hexdigest()

    return snapshot


def verify_api_registration(report):

    from app.main import app

    paths = app.openapi()["paths"]

    for path in sorted(EXPECTED_ROUTES):

        report.check(
            f"GET {path}",
            path in paths
            and "get" in paths[path],
        )

    report.check(
        "Diagnosis APIs are read-only",
        all(
            set(paths.get(path, {})) == {"get"}
            for path in EXPECTED_ROUTES
        ),
    )

    for module in PROTECTED_MODULES:

        report.check(
            f"API isolation: {module}",
            module not in sys.modules,
        )


def verify_celery_registration(report):

    from app.messaging.queue_config import (
        DIAGNOSE_PAYMENT_TASK,
        PAYMENT_DIAGNOSIS_QUEUE,
        TASK_ROUTES,
    )

    from app.workers.celery_app import celery_app

    celery_app.loader.import_default_modules()

    registered = report.check(
        "Diagnosis task registered",
        DIAGNOSE_PAYMENT_TASK in celery_app.tasks,
    )

    route = TASK_ROUTES.get(
        DIAGNOSE_PAYMENT_TASK,
        {},
    )

    report.check(
        "Diagnosis queue routing",
        route.get("queue")
        == PAYMENT_DIAGNOSIS_QUEUE,
    )

    report.check(
        "Diagnosis routing key",
        route.get("routing_key")
        == "payment.diagnosis",
    )

    if registered:

        task = celery_app.tasks[
            DIAGNOSE_PAYMENT_TASK
        ]

        report.check(
            "Late acknowledgement enabled",
            task.acks_late is True,
        )

        report.check(
            "Worker-loss rejection enabled",
            task.reject_on_worker_lost is True,
        )

        report.check(
            "Diagnosis task result ignored",
            task.ignore_result is True,
        )

    else:

        report.skip(
            "Diagnosis task configuration",
            "Task registration failed",
        )

    report.check(
        "Celery imports preserve ML isolation",
        all(
            module not in sys.modules
            for module in PROTECTED_MODULES
        ),
    )


async def verify_database_and_cache(report):

    from sqlalchemy import text

    from app.cache.prediction_cache import (
        prediction_cache,
    )

    from app.cache.redis_client import (
        close_redis_connection,
    )

    from app.db.session import (
        AsyncSessionLocal,
        check_database_connection,
        close_database_connection,
    )

    from app.repositories.prediction_repository import (
        PredictionRepository,
        serialize_prediction,
    )

    from app.services.prediction_query_service import (
        prediction_query_service,
    )

    try:

        connected = await check_database_connection()

        if not report.check(
            "PostgreSQL connectivity",
            connected,
        ):
            return

        async with AsyncSessionLocal() as session:

            result = await session.execute(
                text("""
                    SELECT to_regclass(
                        'public.predictions'
                    ) IS NOT NULL
                """)
            )

            if not report.check(
                "Predictions table exists",
                result.scalar_one() is True,
            ):
                return

            result = await session.execute(
                text("""
                    SELECT relrowsecurity
                    FROM pg_class
                    WHERE oid =
                        'public.predictions'::regclass
                """)
            )

            report.check(
                "Predictions RLS enabled",
                result.scalar_one() is True,
            )

            result = await session.execute(
                text("""
                    SELECT
                        o.status AS outbox_status,
                        o.attempts AS publication_attempts,
                        e.status AS execution_status,
                        e.result_status,
                        e.last_error AS execution_error
                    FROM public.task_outbox AS o
                    LEFT JOIN public.task_executions AS e
                        ON o.id = e.task_id
                    WHERE o.id = CAST(:task_id AS uuid)
                """),
                {"task_id": TASK_ID},
            )

            execution = result.mappings().one_or_none()

            if report.check(
                "Diagnosis execution record exists",
                execution is not None,
            ):

                report.check(
                    "Diagnosis outbox published",
                    execution["outbox_status"]
                    == "published",
                )

                report.check(
                    "Publication attempts recorded",
                    execution["publication_attempts"] >= 1,
                )

                report.check(
                    "Diagnosis execution succeeded",
                    execution["execution_status"]
                    == "succeeded",
                )

                report.check(
                    "Expected diagnosis result",
                    execution["result_status"]
                    == "BLOCKED",
                )

                report.check(
                    "No diagnosis execution error",
                    execution["execution_error"] is None,
                )

            repository = PredictionRepository(session)

            count = await repository.count()

            report.check(
                "Stored predictions available",
                count >= 1,
                count,
            )

            prediction = (
                await repository.get_by_razorpay_id(
                    PAYMENT_ID
                )
            )

            if not report.check(
                "Persisted diagnosis exists",
                prediction is not None,
            ):
                return

            payload = serialize_prediction(
                prediction,
                PAYMENT_ID,
            )

            report.check(
                "Prediction identifier matches",
                str(payload["id"]) == PREDICTION_ID,
                payload["id"],
            )

            report.check(
                "Live diagnosis correctly blocked",
                payload["diagnosis_status"]
                == "BLOCKED",
            )

            report.check(
                "No fabricated failure cause",
                payload["predicted_cause"] is None,
            )

            report.check(
                "No fabricated confidence",
                payload["confidence"] is None,
            )

            report.check(
                "No fabricated probabilities",
                payload["class_probabilities"] is None,
            )

            report.check(
                "No fabricated explanation",
                payload["explanation"] is None,
            )

            features = payload["input_features"]

            available = sum(
                value is not None
                for value in features.values()
            )

            report.check(
                "Live feature contract contains 14 fields",
                len(features) == 14,
                len(features),
            )

            report.check(
                "Incomplete live features detected",
                available < 14,
                f"{available}/14",
            )

            verify_safety(
                report,
                payload,
                "Stored prediction",
            )

            cache_stored = (
                await prediction_cache.set_prediction(
                    payment_id=PAYMENT_ID,
                    prediction=payload,
                )
            )

            report.check(
                "Redis prediction cache write",
                cache_stored is True,
            )

            cached = (
                await prediction_cache.get_prediction(
                    payment_id=PAYMENT_ID,
                )
            )

            report.check(
                "Redis prediction cache read",
                cached is not None,
            )

            report.check(
                "Redis and PostgreSQL consistency",
                cached == payload,
            )

            ttl = await prediction_cache.get_ttl(
                payment_id=PAYMENT_ID,
            )

            report.check(
                "Prediction cache TTL",
                isinstance(ttl, int)
                and 0 < ttl <= 300,
                ttl,
            )

            response = (
                await prediction_query_service.get_prediction(
                    session,
                    payment_id=PAYMENT_ID,
                )
            )

            report.check(
                "Prediction query service",
                response.diagnosis_status == "BLOCKED",
            )

            report.check(
                "Prediction query uses validated cache",
                response.source == "redis",
                response.source,
            )

            explanation = (
                await prediction_query_service.get_explanation(
                    session,
                    payment_id=PAYMENT_ID,
                )
            )

            report.check(
                "Explanation query service",
                explanation.explanation_status
                == "UNAVAILABLE",
            )

            report.check(
                "Unavailable explanation remains null",
                explanation.explanation is None,
            )

            predictions = (
                await prediction_query_service.list_predictions(
                    session,
                    diagnosis_status="BLOCKED",
                    limit=20,
                    offset=0,
                )
            )

            report.check(
                "Prediction pagination and filtering",
                len(predictions.items) >= 1
                and all(
                    item.diagnosis_status == "BLOCKED"
                    for item in predictions.items
                ),
            )

            with patch.object(
                prediction_cache,
                "get_prediction",
                new_callable=AsyncMock,
                return_value=None,
            ), patch.object(
                prediction_cache,
                "set_prediction",
                new_callable=AsyncMock,
                return_value=False,
            ):

                fallback = (
                    await prediction_query_service.get_prediction(
                        session,
                        payment_id=PAYMENT_ID,
                    )
                )

                report.check(
                    "Database fallback when cache unavailable",
                    fallback.source == "database"
                    and fallback.diagnosis_status
                    == "BLOCKED",
                )

            result = await session.execute(
                text("""
                    SELECT
                        COUNT(*) AS total_predictions,

                        COUNT(*) FILTER (
                            WHERE recovery_blocked IS FALSE
                        ) AS recovery_enabled,

                        COUNT(*) FILTER (
                            WHERE automatic_payment_retry_allowed
                                IS TRUE
                        ) AS automatic_retry_enabled,

                        COUNT(*) FILTER (
                            WHERE manual_review_required IS FALSE
                        ) AS manual_review_disabled

                    FROM public.predictions
                """)
            )

            safety = result.mappings().one()

            report.check(
                "All stored predictions block recovery",
                safety["total_predictions"] >= 1
                and safety["recovery_enabled"] == 0,
            )

            report.check(
                "All stored predictions disable automatic retry",
                safety["automatic_retry_enabled"] == 0,
            )

            report.check(
                "All stored predictions require manual review",
                safety["manual_review_disabled"] == 0,
            )

            parameters = {
                "first_id": CONTROLLED_PAYMENT_IDS[0],
                "second_id": CONTROLLED_PAYMENT_IDS[1],
            }

            result = await session.execute(
                text("""
                    SELECT COUNT(*)
                    FROM public.payments
                    WHERE razorpay_payment_id IN (
                        :first_id,
                        :second_id
                    )
                """),
                parameters,
            )

            report.check(
                "No controlled payment records",
                result.scalar_one() == 0,
            )

            result = await session.execute(
                text("""
                    SELECT COUNT(*)
                    FROM public.predictions AS pr
                    JOIN public.payments AS p
                        ON p.id = pr.payment_id
                    WHERE p.razorpay_payment_id IN (
                        :first_id,
                        :second_id
                    )
                """),
                parameters,
            )

            report.check(
                "No controlled prediction records",
                result.scalar_one() == 0,
            )

            result = await session.execute(
                text("""
                    SELECT COUNT(*)
                    FROM public.task_outbox
                    WHERE payload->>'payment_id' IN (
                        :first_id,
                        :second_id
                    )
                """),
                parameters,
            )

            report.check(
                "No controlled outbox records",
                result.scalar_one() == 0,
            )

    finally:

        try:
            await close_redis_connection()

        finally:
            await close_database_connection()


def http_get(url):

    try:

        with urlopen(url, timeout=30) as response:

            payload = json.loads(
                response.read().decode("utf-8")
            )

            return response.status, payload

    except HTTPError as error:

        body = error.read().decode("utf-8")

        try:
            payload = json.loads(body)

        except json.JSONDecodeError:
            payload = {"detail": body}

        return error.code, payload

    except URLError as error:

        raise RuntimeError(
            "FastAPI server is not reachable. "
            "Confirm the server is running "
            "on the configured host and port."
        ) from error


def verify_http_api(report, base_url):

    root = (
        base_url.rstrip("/")
        + "/api/v1/diagnosis"
    )

    status, health = http_get(
        root + "/health"
    )

    report.check(
        "Diagnosis health HTTP response",
        status == 200,
        status,
    )

    report.check(
        "Diagnosis infrastructure healthy",
        health.get("status") == "healthy",
        health.get("status"),
    )

    for dependency in (
        "database_status",
        "redis_status",
        "rabbitmq_status",
    ):

        report.check(
            f"Health: {dependency}",
            health.get(dependency) == "connected",
            health.get(dependency),
        )

    report.check(
        "Diagnosis queue available",
        health.get(
            "diagnosis_queue_available"
        ) is True,
    )

    consumers = health.get(
        "diagnosis_worker_consumers"
    )

    report.check(
        "Diagnosis queue consumer available",
        isinstance(consumers, int)
        and consumers >= 1,
        consumers,
    )

    report.check(
        "API does not claim verified ML runtime",
        health.get("ml_runtime_status")
        == "NOT_VERIFIED",
    )

    report.check(
        "API reports no loaded ML artifacts",
        health.get("api_ml_artifacts_loaded")
        is False,
    )

    verify_safety(
        report,
        health,
        "Diagnosis health",
    )

    status, predictions = http_get(
        root
        + "/predictions"
        + "?diagnosis_status=BLOCKED"
        + "&limit=20&offset=0"
    )

    report.check(
        "Prediction list HTTP response",
        status == 200,
        status,
    )

    items = predictions.get("items", [])

    report.check(
        "Prediction list contains blocked records",
        bool(items)
        and all(
            item.get("diagnosis_status")
            == "BLOCKED"
            for item in items
        ),
    )

    status, prediction = http_get(
        root + "/" + PAYMENT_ID
    )

    report.check(
        "Individual prediction HTTP response",
        status == 200,
        status,
    )

    report.check(
        "HTTP prediction identifier matches",
        prediction.get("id") == PREDICTION_ID,
    )

    report.check(
        "HTTP diagnosis status",
        prediction.get("diagnosis_status")
        == "BLOCKED",
    )

    verify_safety(
        report,
        prediction,
        "HTTP prediction",
    )

    status, explanation = http_get(
        root
        + "/"
        + PAYMENT_ID
        + "/explanation"
    )

    report.check(
        "Explanation HTTP response",
        status == 200,
        status,
    )

    report.check(
        "HTTP explanation correctly unavailable",
        explanation.get("explanation_status")
        == "UNAVAILABLE"
        and explanation.get("explanation") is None,
    )

    error_cases = (
        (
            "Invalid pagination limit",
            "/predictions?limit=0",
            422,
        ),
        (
            "Invalid pagination offset",
            "/predictions?offset=-1",
            422,
        ),
        (
            "Invalid payment identifier",
            "/invalid_payment",
            422,
        ),
        (
            "Missing payment",
            "/pay_nonexistent12345",
            404,
        ),
        (
            "Missing payment explanation",
            "/pay_nonexistent12345/explanation",
            404,
        ),
    )

    for name, path, expected_status in error_cases:

        status, _ = http_get(
            root + path
        )

        report.check(
            name,
            status == expected_status,
            status,
        )


def verify_windows_runtime_protection(report):

    from app.ml.runtime import initialize_ml_runtime

    try:

        initialize_ml_runtime()

    except RuntimeError as error:

        report.check(
            "Windows ML runtime protection",
            str(error)
            == "ML runtime requires a compatible Linux environment.",
            str(error),
        )

    else:

        report.check(
            "Windows ML runtime protection",
            False,
            "ML runtime unexpectedly initialized",
        )


def controlled_features():

    return {
        "error_source": "gateway",
        "error_step": "payment_authorization",
        "error_reason": "timeout",
        "payment_method": "upi",
        "amount_bucket": "medium",
        "hour_of_day": 14,
        "day_of_week": 2,
        "bank_success_rate_1h": 0.75,
        "bank_failure_count_1h": 5,
        "method_success_rate_1h": 0.85,
        "customer_success_rate_30d": 0.90,
        "customer_failure_count_7d": 1,
        "is_month_end": False,
        "is_maintenance_window": False,
    }


def valid_probability(value):

    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and 0 <= value <= 1
    )


def verify_ml_runtime(report):

    if not report.check(
        "Linux execution environment",
        platform.system() == "Linux",
        platform.system(),
    ):
        return

    from app.ml.runtime import (
        initialize_ml_runtime,
        shutdown_ml_runtime,
    )

    from app.ml.model_registry import (
        get_model_registry,
    )

    from app.ml.feature_compatibility import (
        validate_feature_compatibility,
    )

    from app.services.diagnosis_service import (
        diagnosis_service,
    )

    before = artifact_snapshot()

    report.check(
        "Artifact files available",
        len(before) > 0,
        len(before),
    )

    registry = get_model_registry()

    try:

        initialize_ml_runtime()

        first_status = registry.get_status()

        report.check(
            "ML model registry loaded",
            first_status.get("status") == "LOADED",
        )

        report.check(
            "Model version available",
            bool(first_status.get("model_version")),
            first_status.get("model_version"),
        )

        report.check(
            "Seven failure classes configured",
            first_status.get("number_of_classes") == 7,
        )

        report.check(
            "Calibration method available",
            bool(first_status.get("calibration_method")),
            first_status.get("calibration_method"),
        )

        first_artifacts = registry.get_artifacts()

        initialize_ml_runtime()

        second_status = registry.get_status()

        report.check(
            "Model initialization idempotent",
            first_status.get("load_count")
            == second_status.get("load_count"),
        )

        report.check(
            "Artifact instance reused",
            first_artifacts
            is registry.get_artifacts(),
        )

        report.check(
            "Registry automatic retry disabled",
            second_status.get(
                "automatic_payment_retry_allowed"
            ) is False,
        )

        report.check(
            "Registry execution unauthorized",
            second_status.get(
                "execution_authorized"
            ) is False,
        )

        features = controlled_features()

        report.check(
            "Controlled fixture contains 14 features",
            len(features) == 14,
        )

        compatibility = (
            validate_feature_compatibility(features)
        )

        report.check(
            "Complete features accepted",
            compatibility.is_compatible is True,
        )

        report.check(
            "Processed feature dimension",
            compatibility.processed_feature_count == 44,
            compatibility.processed_feature_count,
        )

        incomplete = {
            "error_source": "bank",
            "error_step": "payment_authorization",
            "error_reason": "payment_failed",
            "payment_method": "netbanking",
        }

        incomplete_result = (
            validate_feature_compatibility(incomplete)
        )

        report.check(
            "Incomplete features rejected",
            incomplete_result.is_compatible is False,
        )

        report.check(
            "Incomplete feature status",
            incomplete_result.compatibility_status
            == "INCOMPLETE_FEATURES",
        )

        report.check(
            "Ten missing features identified",
            len(incomplete_result.missing_features)
            == 10,
        )

        unsupported = dict(features)

        unsupported["error_source"] = "bank"

        unsupported_result = (
            validate_feature_compatibility(
                unsupported
            )
        )

        report.check(
            "Unsupported category rejected",
            unsupported_result.is_compatible is False,
        )

        report.check(
            "Unsupported category status",
            unsupported_result.compatibility_status
            == "UNSUPPORTED_CATEGORIES",
        )

        invalid = dict(features)

        invalid["hour_of_day"] = 25

        invalid_result = (
            validate_feature_compatibility(invalid)
        )

        report.check(
            "Invalid feature value rejected",
            invalid_result.is_compatible is False,
        )

        blocked = (
            diagnosis_service.diagnose_features(
                payment_id=CONTROLLED_PAYMENT_IDS[0],
                features=incomplete,
                top_features=5,
            ).to_dict()
        )

        report.check(
            "Incomplete diagnosis safely blocked",
            blocked.get("diagnosis_status")
            == "BLOCKED",
        )

        report.check(
            "Incomplete diagnosis has no inference result",
            blocked.get("diagnosis") is None,
        )

        verify_safety(
            report,
            blocked,
            "Incomplete diagnosis",
        )

        result = (
            diagnosis_service.diagnose_features(
                payment_id=CONTROLLED_PAYMENT_IDS[1],
                features=features,
                top_features=5,
            ).to_dict()
        )

        report.check(
            "Controlled diagnosis completed",
            result.get("diagnosis_status")
            in SUCCESSFUL_STATUSES,
            result.get("diagnosis_status"),
        )

        verify_safety(
            report,
            result,
            "Controlled diagnosis",
        )

        diagnosis = result.get("diagnosis")

        if not report.check(
            "Controlled inference result available",
            isinstance(diagnosis, dict),
        ):

            print(
                "Block reasons:",
                result.get("block_reasons"),
            )

            return

        probabilities = diagnosis.get(
            "probabilities"
        )

        if report.check(
            "Seven calibrated class probabilities",
            isinstance(probabilities, dict)
            and set(probabilities)
            == EXPECTED_CLASSES,
        ):

            valid = report.check(
                "All probabilities are finite and valid",
                all(
                    valid_probability(value)
                    for value in probabilities.values()
                ),
            )

            if valid:

                report.check(
                    "Probability sum equals one",
                    math.isclose(
                        sum(probabilities.values()),
                        1.0,
                        rel_tol=0.0,
                        abs_tol=1e-6,
                    ),
                    sum(probabilities.values()),
                )

                expected_cause = max(
                    probabilities,
                    key=probabilities.get,
                )

                report.check(
                    "Predicted cause matches maximum probability",
                    diagnosis.get("predicted_cause")
                    == expected_cause,
                    diagnosis.get("predicted_cause"),
                )

                confidence = diagnosis.get(
                    "confidence"
                )

                report.check(
                    "Confidence matches predicted probability",
                    valid_probability(confidence)
                    and math.isclose(
                        confidence,
                        probabilities[expected_cause],
                        rel_tol=0.0,
                        abs_tol=1e-8,
                    ),
                    confidence,
                )

        report.check(
            "Normalized entropy within valid range",
            valid_probability(
                diagnosis.get("normalized_entropy")
            ),
            diagnosis.get("normalized_entropy"),
        )

        report.check(
            "Probability margin within valid range",
            valid_probability(
                diagnosis.get("probability_margin")
            ),
            diagnosis.get("probability_margin"),
        )

        report.check(
            "Inference automatic retry disabled",
            diagnosis.get(
                "automatic_payment_retry_allowed"
            ) is False,
        )

        report.check(
            "Explanation status available",
            diagnosis.get("explanation_status")
            == "AVAILABLE",
        )

        explanation = diagnosis.get(
            "explanation"
        )

        if report.check(
            "SHAP explanation generated",
            isinstance(explanation, dict),
        ):

            report.check(
                "Explanation method is SHAP",
                explanation.get("method") == "SHAP",
            )

            report.check(
                "Explanation matches predicted class",
                explanation.get("explained_class")
                == diagnosis.get("predicted_cause"),
            )

            report.check(
                "SHAP output space is raw class margin",
                explanation.get("output_space")
                == "Raw Class Margin",
            )

            report.check(
                "Five top feature contributions",
                len(
                    explanation.get("top_features", [])
                ) == 5,
            )

            report.check(
                "Fourteen raw feature contributions",
                len(
                    explanation.get(
                        "all_feature_contributions",
                        [],
                    )
                ) == 14,
            )

            additivity_error = explanation.get(
                "additivity_error"
            )

            report.check(
                "SHAP additivity validated",
                isinstance(
                    additivity_error,
                    (int, float),
                )
                and math.isfinite(additivity_error)
                and abs(additivity_error) <= 1e-4,
                additivity_error,
            )

            from app.schemas.diagnosis import (
                SHAPExplanation,
            )

            try:

                validated = (
                    SHAPExplanation.model_validate(
                        explanation
                    )
                )

                validated.model_dump_json()

                report.check(
                    "SHAP API schema and serialization",
                    True,
                )

            except Exception as error:

                report.check(
                    "SHAP API schema and serialization",
                    False,
                    str(error),
                )

        try:

            json.dumps(
                result,
                allow_nan=False,
            )

            report.check(
                "Diagnosis JSON serialization",
                True,
            )

        except Exception as error:

            report.check(
                "Diagnosis JSON serialization",
                False,
                str(error),
            )

        section("CONTROLLED DIAGNOSIS RESULT")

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
            "Diagnosis status:",
            result.get("diagnosis_status"),
        )

        print(
            "Calibration method:",
            diagnosis.get("calibration_method"),
        )

        print(
            "Explanation status:",
            diagnosis.get("explanation_status"),
        )

        print(
            "Recovery blocked:",
            result.get("recovery_blocked"),
        )

        print(
            "Automatic retry:",
            result.get(
                "automatic_payment_retry_allowed"
            ),
        )

    finally:

        try:

            shutdown_ml_runtime()

            report.check(
                "ML runtime shutdown completed",
                registry.get_status().get("status")
                == "NOT_LOADED",
            )

        finally:

            after = artifact_snapshot()

            report.check(
                "Existing ML artifacts unchanged",
                before == after,
            )


def main():

    parser = argparse.ArgumentParser(
        description="Verify ML integration readiness"
    )

    parser.add_argument(
        "--mode",
        required=True,
        choices=[
            "infrastructure",
            "runtime",
        ],
    )

    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
    )

    args = parser.parse_args()

    report = VerificationReport()

    section("ML INTEGRATION VERIFICATION")

    print("Mode:", args.mode)
    print("Platform:", platform.system())
    print("Python:", platform.python_version())
    print("Project:", PROJECT_ROOT)

    if args.mode == "infrastructure":

        if not report.check(
            "Windows infrastructure environment",
            platform.system() == "Windows",
        ):
            return report.summary()

        run_group(
            report,
            "API REGISTRATION",
            lambda: verify_api_registration(report),
        )

        run_group(
            report,
            "CELERY REGISTRATION",
            lambda: verify_celery_registration(report),
        )

        run_group(
            report,
            "DATABASE AND CACHE",
            lambda: asyncio.run(
                verify_database_and_cache(report)
            ),
        )

        run_group(
            report,
            "HTTP API VERIFICATION",
            lambda: verify_http_api(
                report,
                args.base_url,
            ),
        )

        run_group(
            report,
            "WINDOWS RUNTIME PROTECTION",
            lambda: verify_windows_runtime_protection(
                report
            ),
        )

    else:

        run_group(
            report,
            "ML RUNTIME VERIFICATION",
            lambda: verify_ml_runtime(report),
        )

    return report.summary()


if __name__ == "__main__":

    sys.exit(main())