"""Verify protected feedback messaging and worker state."""

if __package__:
    from scripts._verification_payment import verification_payment_id
else:
    from _verification_payment import verification_payment_id
import argparse
import asyncio
import platform

from copy import deepcopy
from types import SimpleNamespace
from uuid import UUID, uuid4

from sqlalchemy import select, func
from app.core.exceptions import ResourceConflictError
from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.db.models.payment import Payment
from app.db.models.recovery_outcome import RecoveryOutcome
from app.db.models.recovery_feedback import RecoveryFeedback
from app.db.models.task_outbox import TaskOutbox

from app.cache.redis_client import (
    close_redis_connection,
)

from app.cache.recovery_feedback_cache import (
    recovery_feedback_cache,
)

from app.core.feedback_policy import feedback_policy

from app.messaging.queue_config import (
    TASK_EXCHANGE_NAME,
    TASK_QUEUES,
    TASK_ROUTES,
    DEAD_LETTER_EXCHANGE_NAME,
    DEAD_LETTER_ROUTING_KEY,
    PAYMENT_PROCESSING_QUEUE,
    PAYMENT_DIAGNOSIS_QUEUE,
    RECOVERY_DECISION_QUEUE,
    RECOVERY_EXECUTION_QUEUE,
    RECOVERY_FEEDBACK_QUEUE,
    RECOVERY_FEEDBACK_ROUTING_KEY,
    PROCESS_RECOVERY_FEEDBACK_TASK,
    recovery_feedback_queue,
)

from app.repositories.task_execution_repository import (
    task_execution_repository,
)

from app.repositories.task_outbox_repository import (
    task_outbox_repository,
)

from app.repositories.recovery_execution_repository import (
    RecoveryExecutionRepository,
)

from app.services.outbox_service import outbox_service

from app.services.recovery_feedback_storage_service import (
    recovery_feedback_storage_service,
)

from app.tasks.recovery_feedback_tasks import (
    process_recovery_feedback_task,
    validate_worker_feedback,
    validate_outbox_identity,
    SAFETY_FLAGS,
)

from app.tasks.retry_policy import (
    MAX_EXECUTION_ATTEMPTS,
    MAX_DELIVERY_RETRIES,
    LOCK_RETRY_DELAY_SECONDS,
    calculate_retry_delay,
    is_retryable_error,
)

from app.workers.celery_app import celery_app


DEFAULT_PAYMENT_ID = verification_payment_id()


class Verification:

    def __init__(self):

        self.passed = 0
        self.failed = 0

    def check(self, condition, description):

        if condition:

            self.passed += 1
            print(f"[PASSED] {description}")

        else:

            self.failed += 1
            print(f"[FAILED] {description}")

    def rejects(self, operation, description):

        try:

            operation()

        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            ResourceConflictError,
        ):

            self.check(True, description)

        else:

            self.check(False, description)

    def summary(self):

        print("\n" + "=" * 70)
        print("RECOVERY FEEDBACK WORKER VERIFICATION SUMMARY")
        print("=" * 70)

        print(
            "Total checks:",
            self.passed + self.failed,
        )

        print("Passed:", self.passed)
        print("Failed:", self.failed)
        print("Skipped: 0")

        print(
            "Final status:",
            "PASSED" if self.failed == 0 else "FAILED",
        )


def verify_configuration(v):

    print("\nMESSAGING CONFIGURATION")

    queue_names = {
        queue.name for queue in TASK_QUEUES
    }

    expected_queues = {
        PAYMENT_PROCESSING_QUEUE,
        PAYMENT_DIAGNOSIS_QUEUE,
        RECOVERY_DECISION_QUEUE,
        RECOVERY_EXECUTION_QUEUE,
        RECOVERY_FEEDBACK_QUEUE,
    }

    v.check(
        len(TASK_QUEUES) == 5,
        "Five processing queues configured",
    )

    v.check(
        queue_names == expected_queues,
        "Processing queue names are correct",
    )

    for name in sorted(expected_queues):

        v.check(
            name in queue_names,
            f"Queue configured: {name}",
        )

    v.check(
        recovery_feedback_queue.durable is True,
        "Feedback queue is durable",
    )

    v.check(
        recovery_feedback_queue.auto_delete is False,
        "Feedback queue is persistent",
    )

    v.check(
        recovery_feedback_queue.exchange.name
        == TASK_EXCHANGE_NAME,
        "Feedback exchange configured",
    )

    v.check(
        recovery_feedback_queue.routing_key
        == RECOVERY_FEEDBACK_ROUTING_KEY,
        "Feedback routing key configured",
    )

    v.check(
        recovery_feedback_queue.queue_arguments[
            "x-dead-letter-exchange"
        ] == DEAD_LETTER_EXCHANGE_NAME,
        "Dead-letter exchange configured",
    )

    v.check(
        recovery_feedback_queue.queue_arguments[
            "x-dead-letter-routing-key"
        ] == DEAD_LETTER_ROUTING_KEY,
        "Dead-letter routing configured",
    )

    v.check(
        TASK_ROUTES.get(
            PROCESS_RECOVERY_FEEDBACK_TASK
        ) == {
            "queue": RECOVERY_FEEDBACK_QUEUE,
            "exchange": TASK_EXCHANGE_NAME,
            "routing_key": RECOVERY_FEEDBACK_ROUTING_KEY,
        },
        "Feedback task route is correct",
    )

    v.check(
        "app.tasks.recovery_feedback_tasks"
        in celery_app.conf.imports,
        "Feedback task module registered",
    )

    v.check(
        PROCESS_RECOVERY_FEEDBACK_TASK
        in celery_app.tasks,
        "Feedback Celery task registered",
    )

    task = celery_app.tasks[
        PROCESS_RECOVERY_FEEDBACK_TASK
    ]

    v.check(
        task.acks_late is True,
        "Late task acknowledgment enabled",
    )

    v.check(
        task.reject_on_worker_lost is True,
        "Worker loss protection enabled",
    )

    v.check(
        task.ignore_result is True,
        "Celery result backend not required",
    )

    v.check(
        celery_app.conf.task_create_missing_queues
        is False,
        "Unexpected queue creation disabled",
    )

    v.check(
        MAX_EXECUTION_ATTEMPTS == 5,
        "Execution attempt limit",
    )

    v.check(
        MAX_DELIVERY_RETRIES == 20,
        "Delivery retry limit",
    )

    v.check(
        LOCK_RETRY_DELAY_SECONDS == 30,
        "Execution lock retry delay",
    )

    v.check(
        calculate_retry_delay(1) == 30,
        "Initial retry delay",
    )

    v.check(
        calculate_retry_delay(2) == 60,
        "Exponential retry delay",
    )

    v.check(
        calculate_retry_delay(20) == 900,
        "Maximum retry delay",
    )

    v.check(
        is_retryable_error(ConnectionError()),
        "Connection failure is retryable",
    )

    v.check(
        not is_retryable_error(ValueError()),
        "Invalid input is not retryable",
    )

    print("\nLEARNING POLICY")

    for field in (
        "feedback_enabled",
        "live_learning_enabled",
        "posterior_updates_enabled",
        "controlled_learning_enabled",
    ):

        v.check(
            getattr(feedback_policy, field) is False,
            f"Policy disabled: {field}",
        )

    v.check(
        feedback_policy.simulation_only is True,
        "Simulation-only policy preserved",
    )

    v.check(
        feedback_policy.deployment_status
        == "NOT_APPROVED",
        "Deployment remains unapproved",
    )

    for status in (
        "PENDING",
        "SUCCESS",
        "FAILED",
        "BLOCKED",
        "STOPPED",
        "SIMULATED",
        "UNKNOWN",
    ):

        v.check(
            not feedback_policy.allows_learning(
                outcome_status=status
            ),
            f"Learning prohibited: {status}",
        )


def verify_broker(v):

    print("\nRABBITMQ VERIFICATION")

    with celery_app.connection_for_read() as connection:

        connection.connect()

        channel = connection.channel()

        try:

            result = channel.queue_declare(
                queue=RECOVERY_FEEDBACK_QUEUE,
                passive=True,
            )

            queue_name = result[0]
            message_count = result[1]
            consumer_count = result[2]

            print("Queue:", queue_name)
            print("Messages:", message_count)
            print("Consumers:", consumer_count)

            v.check(
                queue_name == RECOVERY_FEEDBACK_QUEUE,
                "Feedback queue exists in RabbitMQ",
            )

            v.check(
                consumer_count >= 1,
                "Feedback worker connected",
            )

        finally:

            channel.close()


def verify_outbox_validation(
    v,
    *,
    task_id,
    payment_id,
    decision_id,
    execution_id,
):

    print("\nOUTBOX IDENTITY VALIDATION")

    fixture = {
        "id": task_id,
        "task_name": PROCESS_RECOVERY_FEEDBACK_TASK,
        "queue_name": RECOVERY_FEEDBACK_QUEUE,
        "routing_key": RECOVERY_FEEDBACK_ROUTING_KEY,
        "payload": {
            "payment_id": payment_id,
            "decision_id": str(decision_id),
            "execution_id": str(execution_id),
        },
        "idempotency_key": (
            f"recovery_feedback:{payment_id}"
        ),
        "status": "published",
    }

    def validate(record):

        validate_outbox_identity(
            record,
            task_id=task_id,
            payment_id=payment_id,
            decision_id=decision_id,
            execution_id=execution_id,
        )

    validate(SimpleNamespace(**fixture))

    v.check(
        True,
        "Valid outbox identity accepted",
    )

    v.rejects(
        lambda: validate(None),
        "Missing outbox rejected",
    )

    invalid_fields = {
        "id": uuid4(),
        "task_name": "unknown.task",
        "queue_name": "unknown.queue",
        "routing_key": "unknown.route",
        "idempotency_key": "invalid:key",
        "status": "pending",
    }

    for field, value in invalid_fields.items():

        invalid = deepcopy(fixture)
        invalid[field] = value

        v.rejects(
            lambda: validate(
                SimpleNamespace(**invalid)
            ),
            f"Invalid outbox {field} rejected",
        )

    for field in (
        "payment_id",
        "decision_id",
        "execution_id",
    ):

        invalid = deepcopy(fixture)

        invalid["payload"][field] = (
            "pay_invalid"
            if field == "payment_id"
            else str(uuid4())
        )

        v.rejects(
            lambda: validate(
                SimpleNamespace(**invalid)
            ),
            f"Invalid payload {field} rejected",
        )


async def verify_database(v, payment_id):

    print("\nDATABASE VERIFICATION")

    async with AsyncSessionLocal() as session:

        execution = await (
            RecoveryExecutionRepository(session)
            .get_payload(payment_id=payment_id)
        )

        if execution is None:
            raise RuntimeError(
                "Recovery execution not found."
            )

        decision_id = UUID(
            execution["decision_id"]
        )

        execution_id = UUID(
            execution["execution_id"]
        )

        outbox = await (
            task_outbox_repository
            .get_by_idempotency_key(
                session,
                f"recovery_feedback:{payment_id}",
            )
        )

        if outbox is None:
            raise RuntimeError(
                "Feedback outbox not found."
            )

        task_id = outbox.id

        validate_outbox_identity(
            outbox,
            task_id=task_id,
            payment_id=payment_id,
            decision_id=decision_id,
            execution_id=execution_id,
        )

        v.check(
            True,
            "Stored outbox identity is valid",
        )

        v.check(
            outbox.status == "published",
            "Feedback outbox published",
        )

        v.check(
            outbox.max_attempts == 5,
            "Outbox publication attempt limit",
        )

        task = await (
            task_execution_repository.get_by_id(
                session,
                task_id,
            )
        )

        if task is None:
            raise RuntimeError(
                "Feedback worker has not processed task."
            )

        v.check(
            task.task_name
            == PROCESS_RECOVERY_FEEDBACK_TASK,
            "Feedback task identity",
        )

        v.check(
            task.payment_id == payment_id,
            "Feedback task payment identity",
        )

        v.check(
            task.status == "succeeded",
            "Feedback task succeeded",
        )

        v.check(
            task.result_status == "NOT_ELIGIBLE",
            "Feedback is not learning eligible",
        )

        v.check(
            1 <= task.attempts <= MAX_EXECUTION_ATTEMPTS,
            "Feedback attempts within limit",
        )

        v.check(
            task.lock_token is None,
            "Feedback claim released",
        )

        v.check(
            task.locked_at is None,
            "Feedback lock cleared",
        )

        v.check(
            task.completed_at is not None,
            "Feedback completion recorded",
        )

        attempts = task.attempts

        feedback = await (
            recovery_feedback_storage_service
            ._read_database_feedback(
                session,
                payment_id=payment_id,
            )
        )

        if feedback is None:
            raise RuntimeError(
                "Stored feedback not found."
            )

        validate_worker_feedback(
            feedback,
            payment_id=payment_id,
            decision_id=decision_id,
            execution_id=execution_id,
        )

        v.check(
            True,
            "Worker feedback payload validation",
        )

        outcome = feedback["outcome"]
        reward = feedback["feedback"]

        v.check(
            outcome["outcome_status"]
            == execution["execution_status"],
            "Outcome matches protected execution",
        )

        v.check(
            outcome["payment_id"] == payment_id,
            "Stored outcome payment identity",
        )

        v.check(
            outcome["execution_id"] == str(execution_id),
            "Stored outcome execution identity",
        )

        v.check(
            outcome["decision_id"] == str(decision_id),
            "Stored outcome decision identity",
        )

        v.check(
            reward["outcome_id"] == outcome["outcome_id"],
            "Feedback references correct outcome",
        )

        print("\nSAFETY VERIFICATION")

        for name, record in (
            ("Outcome", outcome),
            ("Feedback", reward),
        ):

            for field, expected in SAFETY_FLAGS.items():

                v.check(
                    record[field] == expected,
                    f"{name}: {field}",
                )

            v.check(
                record["reward"] is None,
                f"{name}: no reward",
            )

            v.check(
                record["recovered_amount_paise"] == 0,
                f"{name}: no recovered amount",
            )

        v.check(
            reward["reward_assigned"] is False,
            "No reward assigned",
        )

        v.check(
            reward["reward_eligible"] is False,
            "No reward eligibility",
        )

        v.check(
            reward["alpha_increment"] == 0,
            "Alpha remains unchanged",
        )

        v.check(
            reward["beta_increment"] == 0,
            "Beta remains unchanged",
        )

        internal_payment_id = await session.scalar(
            select(Payment.id).where(
                Payment.razorpay_payment_id
                == payment_id
            )
        )

        outcome_count = await session.scalar(
            select(func.count(RecoveryOutcome.id))
            .where(
                RecoveryOutcome.payment_id
                == internal_payment_id
            )
        )

        feedback_count = await session.scalar(
            select(func.count(RecoveryFeedback.id))
            .where(
                RecoveryFeedback.outcome_id
                == UUID(outcome["outcome_id"])
            )
        )

        outbox_count = await session.scalar(
            select(func.count(TaskOutbox.id))
            .where(
                TaskOutbox.idempotency_key
                == f"recovery_feedback:{payment_id}"
            )
        )

        v.check(
            outcome_count == 1,
            "Exactly one recovery outcome",
        )

        v.check(
            feedback_count == 1,
            "Exactly one recovery feedback record",
        )

        v.check(
            outbox_count == 1,
            "Exactly one feedback outbox",
        )

        await session.rollback()

        async with session.begin():

            duplicate = await (
                outbox_service.enqueue_recovery_feedback(
                    session,
                    payment_id=payment_id,
                    decision_id=decision_id,
                    execution_id=execution_id,
                )
            )

            v.check(
                duplicate.id == task_id,
                "Duplicate enqueue preserves task UUID",
            )

    print("\nSTORED FEEDBACK")

    print("Task ID:", task_id)
    print("Decision ID:", decision_id)
    print("Execution ID:", execution_id)
    print("Outcome ID:", outcome["outcome_id"])
    print("Feedback ID:", reward["reward_id"])
    print("Attempts:", attempts)

    return {
        "task_id": task_id,
        "decision_id": decision_id,
        "execution_id": execution_id,
        "feedback": feedback,
        "attempts": attempts,
    }


async def verify_cache(
    v,
    *,
    payment_id,
    state,
):

    print("\nREDIS VERIFICATION")

    retrieved = await (
        recovery_feedback_storage_service
        .get_feedback(
            payment_id=payment_id
        )
    )

    v.check(
        retrieved["data"] == state["feedback"],
        "Storage retrieval preserves feedback",
    )

    cached = await (
        recovery_feedback_cache.get_feedback(
            payment_id=payment_id
        )
    )

    v.check(
        cached == state["feedback"],
        "Redis matches committed PostgreSQL feedback",
    )

    ttl = await recovery_feedback_cache.get_ttl(
        payment_id=payment_id
    )

    print("Cache TTL:", ttl)

    v.check(
        ttl is not None and 0 < ttl <= 300,
        "Feedback cache expiration",
    )


def verify_unsafe_feedback(
    v,
    *,
    payment_id,
    state,
):

    print("\nUNSAFE FEEDBACK VALIDATION")

    invalid_fields = (
        ("outcome", "reward", 1),
        ("outcome", "learning_allowed", True),
        ("outcome", "execution_authorized", True),
        ("outcome", "outcome_verified", True),
        ("outcome", "posterior_updated", True),
        ("outcome", "outcome_status", "SUCCESS"),
        ("outcome", "outcome_status", "FAILED"),
        ("feedback", "reward_assigned", True),
        ("feedback", "reward_eligible", True),
        ("feedback", "alpha_increment", 1),
        ("feedback", "beta_increment", 1),
        ("feedback", "posterior_updated", True),
        ("feedback", "outcome_id", str(uuid4())),
        ("feedback", "execution_id", str(uuid4())),
        ("observation", "payment_id", "pay_invalid"),
    )

    for section, field, value in invalid_fields:

        invalid = deepcopy(state["feedback"])
        invalid[section][field] = value

        v.rejects(
            lambda: validate_worker_feedback(
                invalid,
                payment_id=payment_id,
                decision_id=state["decision_id"],
                execution_id=state["execution_id"],
            ),
            f"Unsafe feedback rejected: {section}.{field}",
        )


async def verify_linux_worker(
    v,
    *,
    payment_id,
    state,
):

    print("\nLINUX WORKER VERIFICATION")

    if platform.system() != "Linux":

        raise RuntimeError(
            "Linux verification requires Ubuntu WSL."
        )

    request = {
        "task_id": state["task_id"],
        "payment_id": payment_id,
        "decision_id": state["decision_id"],
        "execution_id": state["execution_id"],
    }

    result = await process_recovery_feedback_task(
        **request
    )

    v.check(
        result["status"] == "duplicate",
        "Duplicate worker delivery ignored",
    )

    invalid_requests = (
        {"task_id": uuid4()},
        {"payment_id": "pay_invalid"},
        {"decision_id": uuid4()},
        {"execution_id": uuid4()},
    )

    for index, changes in enumerate(
        invalid_requests,
        start=1,
    ):

        rejected = False

        try:

            await process_recovery_feedback_task(
                **{**request, **changes}
            )

        except ValueError:

            rejected = True

        v.check(
            rejected,
            f"Invalid worker request rejected: {index}",
        )

    async with AsyncSessionLocal() as session:

        task = await (
            task_execution_repository.get_by_id(
                session,
                state["task_id"],
            )
        )

        v.check(
            task is not None
            and task.status == "succeeded",
            "Original successful task preserved",
        )

        v.check(
            task is not None
            and task.attempts == state["attempts"],
            "Duplicate delivery did not increase attempts",
        )

        feedback = await (
            recovery_feedback_storage_service
            ._read_database_feedback(
                session,
                payment_id=payment_id,
            )
        )

        v.check(
            feedback == state["feedback"],
            "Original feedback records unchanged",
        )


async def main():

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

    v = Verification()

    try:

        verify_configuration(v)

        if args.mode in {
            "database",
            "linux",
        }:

            verify_broker(v)

            state = await verify_database(
                v,
                args.payment_id,
            )

            verify_outbox_validation(
                v,
                task_id=state["task_id"],
                payment_id=args.payment_id,
                decision_id=state["decision_id"],
                execution_id=state["execution_id"],
            )

            await verify_cache(
                v,
                payment_id=args.payment_id,
                state=state,
            )

            verify_unsafe_feedback(
                v,
                payment_id=args.payment_id,
                state=state,
            )

        if args.mode == "linux":

            await verify_linux_worker(
                v,
                payment_id=args.payment_id,
                state=state,
            )

    except Exception as error:

        v.check(
            False,
            f"{type(error).__name__}: {error}",
        )

        raise

    finally:

        v.summary()

        try:

            await close_redis_connection()

        finally:

            await close_database_connection()

    return 0 if v.failed == 0 else 1


if __name__ == "__main__":

    raise SystemExit(
        asyncio.run(main())
    )