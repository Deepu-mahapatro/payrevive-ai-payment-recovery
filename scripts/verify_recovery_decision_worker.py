"""Verify recovery decision messaging and execution."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import asyncio
import json
import platform
import sys

from uuid import UUID, uuid4

from sqlalchemy import select, func

from app.db.models import (
    Payment,
    Prediction,
    RecoveryDecision,
)

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.db.models.task_outbox import TaskOutbox

from app.db.models.task_execution import TaskExecution

from app.cache.redis_client import (
    close_redis_connection,
)

from app.cache.recovery_decision_cache import (
    recovery_decision_cache,
)

from app.messaging.queue_config import (
    TASK_QUEUES,
    TASK_ROUTES,
    TASK_EXCHANGE_NAME,
    DECIDE_RECOVERY_TASK,
    RECOVERY_DECISION_QUEUE,
    RECOVERY_DECISION_ROUTING_KEY,
    DEAD_LETTER_EXCHANGE_NAME,
    DEAD_LETTER_ROUTING_KEY,
)

from app.repositories.recovery_decision_repository import (
    RecoveryDecisionRepository,
    SAFETY_FLAGS,
    validate_timestamp,
)

from app.services.outbox_service import (
    outbox_service,
)

from app.services.recovery_decision_storage_service import (
    recovery_decision_storage_service,
)

from app.tasks.recovery_decision_tasks import (
    decide_recovery,
    execute_recovery_decision,
    validate_worker_decision,
)

from app.workers.celery_app import celery_app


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
            "RECOVERY DECISION WORKER "
            "VERIFICATION SUMMARY"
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


def verify_configuration(report):

    queues = {
        queue.name: queue
        for queue in TASK_QUEUES
    }

    report.check(
        "Three processing queues configured",
        len(queues) == 3,
    )

    report.require(
        "Recovery decision queue registered",
        RECOVERY_DECISION_QUEUE in queues,
    )

    queue = queues[
        RECOVERY_DECISION_QUEUE
    ]

    report.check(
        "Recovery queue durable",
        queue.durable is True,
    )

    report.check(
        "Recovery queue not auto deleted",
        queue.auto_delete is False,
    )

    report.check(
        "Recovery queue exchange",
        queue.exchange.name
        == TASK_EXCHANGE_NAME,
    )

    report.check(
        "Recovery queue routing key",
        queue.routing_key
        == RECOVERY_DECISION_ROUTING_KEY,
    )

    report.check(
        "Recovery dead letter exchange",
        queue.queue_arguments[
            "x-dead-letter-exchange"
        ] == DEAD_LETTER_EXCHANGE_NAME,
    )

    report.check(
        "Recovery dead letter routing key",
        queue.queue_arguments[
            "x-dead-letter-routing-key"
        ] == DEAD_LETTER_ROUTING_KEY,
    )

    report.check(
        "Recovery task route",
        TASK_ROUTES[DECIDE_RECOVERY_TASK]
        == {
            "queue": RECOVERY_DECISION_QUEUE,
            "exchange": TASK_EXCHANGE_NAME,
            "routing_key": (
                RECOVERY_DECISION_ROUTING_KEY
            ),
        },
    )

    report.check(
        "Recovery task module imported by Celery",
        "app.tasks.recovery_decision_tasks"
        in celery_app.conf.imports,
    )

    report.check(
        "Recovery task name",
        decide_recovery.name
        == DECIDE_RECOVERY_TASK,
    )

    report.check(
        "Recovery task late acknowledgement",
        decide_recovery.acks_late is True,
    )

    report.check(
        "Recovery worker loss rejection",
        decide_recovery.reject_on_worker_lost
        is True,
    )

    report.check(
        "Recovery task result disabled",
        decide_recovery.ignore_result is True,
    )

    report.check(
        "Recovery delivery retry limit",
        decide_recovery.max_retries == 20,
    )

    report.check(
        "Persistent task delivery",
        celery_app.conf.task_default_delivery_mode
        == 2,
    )

    report.check(
        "Automatic queue creation disabled",
        celery_app.conf.task_create_missing_queues
        is False,
    )

    report.check(
        "Publisher confirmations enabled",
        celery_app.conf.broker_transport_options.get(
            "confirm_publish"
        ) is True,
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


def verify_broker(report):

    with celery_app.connection_for_write() as connection:

        connection.ensure_connection(
            max_retries=0
        )

        report.check(
            "RabbitMQ connection successful",
            True,
        )

        channel = connection.channel()

        try:

            queue_state = channel.queue_declare(
                queue=RECOVERY_DECISION_QUEUE,
                passive=True,
            )

            report.check(
                "Recovery queue exists in RabbitMQ",
                True,
            )

            report.check(
                "Recovery worker consumer available",
                queue_state.consumer_count >= 1,
            )

            print(
                "Recovery queue messages:",
                queue_state.message_count,
            )

            print(
                "Recovery queue consumers:",
                queue_state.consumer_count,
            )

        finally:

            channel.close()


async def verify_database(
    report,
    payment_id,
):

    async with AsyncSessionLocal() as session:

        payment = await session.scalar(
            select(Payment).where(
                Payment.razorpay_payment_id
                == payment_id
            )
        )

        report.require(
            "Payment exists",
            payment is not None,
        )

        prediction = await session.scalar(
            select(Prediction).where(
                Prediction.payment_id
                == payment.id
            )
        )

        report.require(
            "Prediction exists",
            prediction is not None,
        )

        outbox = await session.scalar(
            select(TaskOutbox).where(
                TaskOutbox.idempotency_key
                == f"recovery_decision:{payment_id}"
            )
        )

        report.require(
            "Recovery outbox exists",
            outbox is not None,
        )

        task_id = outbox.id

        report.check(
            "Recovery outbox task name",
            outbox.task_name
            == DECIDE_RECOVERY_TASK,
        )

        report.check(
            "Recovery outbox queue",
            outbox.queue_name
            == RECOVERY_DECISION_QUEUE,
        )

        report.check(
            "Recovery outbox routing key",
            outbox.routing_key
            == RECOVERY_DECISION_ROUTING_KEY,
        )

        report.check(
            "Recovery outbox payload",
            outbox.payload
            == {"payment_id": payment_id},
        )

        report.check(
            "Recovery outbox published",
            outbox.status == "published",
        )

        report.check(
            "Recovery publication error absent",
            outbox.last_error is None,
        )

        report.check(
            "Recovery publication timestamp",
            outbox.published_at is not None,
        )

        execution = await session.scalar(
            select(TaskExecution).where(
                TaskExecution.task_id == task_id
            )
        )

        report.require(
            "Recovery task execution exists",
            execution is not None,
        )

        report.check(
            "Recovery execution succeeded",
            execution.status == "succeeded",
        )

        report.check(
            "Recovery execution task name",
            execution.task_name
            == DECIDE_RECOVERY_TASK,
        )

        report.check(
            "Recovery execution payment identity",
            execution.payment_id == payment_id,
        )

        report.check(
            "Recovery execution attempts valid",
            1 <= execution.attempts <= 5,
        )

        report.check(
            "Recovery execution completed",
            execution.completed_at is not None,
        )

        report.check(
            "Recovery execution lock released",
            execution.lock_token is None
            and execution.locked_at is None,
        )

        report.check(
            "Recovery execution error absent",
            execution.last_error is None,
        )

        repository = RecoveryDecisionRepository(
            session
        )

        decision = await repository.get_payload(
            payment_id=payment_id
        )

        report.require(
            "Recovery decision persisted",
            decision is not None,
        )

        report.check(
            "Recovery decision UUID valid",
            isinstance(
                UUID(decision["decision_id"]),
                UUID,
            ),
        )

        report.check(
            "Recovery decision payment identity",
            decision["internal_payment_id"]
            == str(payment.id),
        )

        report.check(
            "Recovery decision prediction identity",
            decision["prediction_id"]
            == str(prediction.id),
        )

        report.check(
            "Recovery decision source",
            decision["decision_source"]
            == "DATABASE",
        )

        report.check(
            "Recovery execution result matches decision",
            execution.result_status
            == decision["decision_status"],
        )

        report.check(
            "Known paid order stops recovery",
            decision["selected_action"]
            == "STOP_RETRY",
        )

        report.check(
            "Known order outstanding amount zero",
            decision["outstanding_amount_paise"]
            == 0,
        )

        report.check(
            "Recovery timestamps valid",
            validate_timestamp(
                decision["updated_at"]
            )
            >= validate_timestamp(
                decision["created_at"]
            ),
        )

        report.check(
            "Recovery decision has no policy scores",
            decision["action_scores"] == [],
        )

        report.check(
            "Recovery decision explanation available",
            bool(
                decision["explanation"][
                    "block_reasons"
                ]
            ),
        )

        for field, expected in SAFETY_FLAGS.items():

            value = decision.get(field)

            valid = (
                value is expected
                if isinstance(expected, bool)
                else value == expected
            )

            report.check(
                f"Recovery safety: {field}",
                valid,
            )

        validate_worker_decision(
            decision,
            payment_id,
        )

        report.check(
            "Worker decision validation successful",
            True,
        )

        count = await session.scalar(
            select(func.count())
            .select_from(RecoveryDecision)
            .where(
                RecoveryDecision.payment_id
                == payment.id
            )
        )

        report.check(
            "Exactly one decision per payment",
            count == 1,
        )

        original_attempts = execution.attempts

    cached = await recovery_decision_cache.get_decision(
        payment_id=payment_id
    )

    report.check(
        "Redis decision matches PostgreSQL",
        cached == decision,
    )

    ttl = await recovery_decision_cache.get_ttl(
        payment_id=payment_id
    )

    report.check(
        "Recovery cache TTL valid",
        ttl is not None
        and 0 < ttl <= 300,
    )

    async with AsyncSessionLocal() as session:

        async with session.begin():

            duplicate = (
                await outbox_service
                .enqueue_recovery_decision(
                    session,
                    payment_id=payment_id,
                )
            )

            report.check(
                "Duplicate enqueue returns original task",
                duplicate.id == task_id,
            )

            report.check(
                "Duplicate enqueue preserves published status",
                duplicate.status == "published",
            )

    print("\nPERSISTED RECOVERY DECISION")

    print(
        json.dumps(
            decision,
            indent=4,
            allow_nan=False,
        )
    )

    return task_id, original_attempts, decision


async def verify_duplicate_execution(
    report,
    payment_id,
    task_id,
    original_attempts,
    original_decision,
):

    report.require(
        "Linux recovery execution environment",
        platform.system() == "Linux",
    )

    outcome = await execute_recovery_decision(
        task_id=task_id,
        payment_id=payment_id,
    )

    report.check(
        "Duplicate task execution safely ignored",
        outcome["status"] == "duplicate",
    )

    try:

        await execute_recovery_decision(
            task_id=uuid4(),
            payment_id=payment_id,
        )

    except ValueError:

        report.check(
            "Unknown outbox task rejected",
            True,
        )

    else:

        report.check(
            "Unknown outbox task rejected",
            False,
        )

    try:

        await execute_recovery_decision(
            task_id=task_id,
            payment_id="pay_invalid",
        )

    except ValueError:

        report.check(
            "Mismatched task payment rejected",
            True,
        )

    else:

        report.check(
            "Mismatched task payment rejected",
            False,
        )

    async with AsyncSessionLocal() as session:

        execution = await session.scalar(
            select(TaskExecution).where(
                TaskExecution.task_id == task_id
            )
        )

        report.check(
            "Duplicate execution attempts unchanged",
            execution.attempts
            == original_attempts,
        )

        repository = RecoveryDecisionRepository(
            session
        )

        current = await repository.get_payload(
            payment_id=payment_id
        )

        report.check(
            "Duplicate preserves original decision",
            current == original_decision,
        )


async def verify_transaction_rollback(
    report,
    payment_id,
):

    from unittest.mock import patch, AsyncMock

    repository_service = (
        recovery_decision_storage_service
    )

    with patch.object(
        repository_service,
        "cache_committed_decision",
        new=AsyncMock(return_value=True),
    ) as cache_mock:

        async with AsyncSessionLocal() as session:

            transaction = await session.begin()

            result = (
                await repository_service
                .persist_in_transaction(
                    session,
                    payment_id=payment_id,
                )
            )

            report.check(
                "Transaction storage returns existing decision",
                result["created"] is False,
            )

            report.check(
                "Transaction remains caller controlled",
                session.in_transaction(),
            )

            await transaction.rollback()

            report.check(
                "Caller transaction rollback successful",
                not session.in_transaction(),
            )

        report.check(
            "No cache write before commit",
            cache_mock.await_count == 0,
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

        verify_broker(report)

        task_id, attempts, decision = (
            await verify_database(
                report,
                payment_id,
            )
        )

        await verify_transaction_rollback(
            report,
            payment_id,
        )

        if mode == "linux":

            await verify_duplicate_execution(
                report,
                payment_id,
                task_id,
                attempts,
                decision,
            )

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
            "linux",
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