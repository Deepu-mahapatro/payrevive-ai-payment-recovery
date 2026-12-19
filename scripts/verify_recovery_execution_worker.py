"""Verify recovery execution messaging and worker state."""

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

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.db.models.payment import Payment
from app.db.models.recovery_decision import RecoveryDecision
from app.db.models.recovery_execution import RecoveryExecution
from app.db.models.task_outbox import TaskOutbox

from app.cache.redis_client import close_redis_connection

from app.cache.recovery_execution_cache import (
    recovery_execution_cache,
)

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
    RECOVERY_EXECUTION_ROUTING_KEY,
    EXECUTE_RECOVERY_TASK,
    recovery_execution_queue,
)

from app.repositories.task_execution_repository import (
    task_execution_repository,
)

from app.repositories.task_outbox_repository import (
    task_outbox_repository,
)

from app.repositories.recovery_execution_repository import (
    RecoveryExecutionRepository,
    SAFETY_FLAGS,
)

from app.services.outbox_service import outbox_service

from app.services.recovery_execution_storage_service import (
    recovery_execution_storage_service,
)

from app.tasks.recovery_execution_tasks import (
    execute_recovery_task,
    validate_worker_execution,
    validate_outbox_identity,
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
        ):

            self.check(True, description)

        else:

            self.check(False, description)

    def summary(self):

        print("\nVERIFICATION SUMMARY")

        print(
            f"Total checks: "
            f"{self.passed + self.failed}"
        )

        print(f"Passed: {self.passed}")
        print(f"Failed: {self.failed}")
        print("Skipped: 0")

        print(
            "Status:",
            "PASSED" if self.failed == 0 else "FAILED",
        )


def verify_configuration(v):

    print("\nMESSAGING CONFIGURATION")

    queue_names = {
        queue.name for queue in TASK_QUEUES
    }

    v.check(
        len(TASK_QUEUES) == 5,
        "Four processing queues configured",
    )

    for name in (
        PAYMENT_PROCESSING_QUEUE,
        PAYMENT_DIAGNOSIS_QUEUE,
        RECOVERY_DECISION_QUEUE,
        RECOVERY_EXECUTION_QUEUE,
    ):

        v.check(
            name in queue_names,
            f"Queue configured: {name}",
        )

    v.check(
        recovery_execution_queue.durable is True,
        "Execution queue is durable",
    )

    v.check(
        recovery_execution_queue.auto_delete is False,
        "Execution queue is persistent",
    )

    v.check(
        recovery_execution_queue.exchange.name
        == TASK_EXCHANGE_NAME,
        "Execution exchange configured",
    )

    v.check(
        recovery_execution_queue.routing_key
        == RECOVERY_EXECUTION_ROUTING_KEY,
        "Execution routing key configured",
    )

    v.check(
        recovery_execution_queue.queue_arguments[
            "x-dead-letter-exchange"
        ] == DEAD_LETTER_EXCHANGE_NAME,
        "Dead-letter exchange configured",
    )

    v.check(
        recovery_execution_queue.queue_arguments[
            "x-dead-letter-routing-key"
        ] == DEAD_LETTER_ROUTING_KEY,
        "Dead-letter routing configured",
    )

    route = TASK_ROUTES.get(
        EXECUTE_RECOVERY_TASK
    )

    v.check(
        route is not None,
        "Execution task route registered",
    )

    v.check(
        route == {
            "queue": RECOVERY_EXECUTION_QUEUE,
            "exchange": TASK_EXCHANGE_NAME,
            "routing_key": RECOVERY_EXECUTION_ROUTING_KEY,
        },
        "Execution task route is correct",
    )

    v.check(
        "app.tasks.recovery_execution_tasks"
        in celery_app.conf.imports,
        "Execution task module registered",
    )

    v.check(
        EXECUTE_RECOVERY_TASK in celery_app.tasks,
        "Execution Celery task registered",
    )

    task = celery_app.tasks[
        EXECUTE_RECOVERY_TASK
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


def verify_broker(v):

    print("\nRABBITMQ VERIFICATION")

    with celery_app.connection_for_read() as connection:

        connection.connect()

        channel = connection.channel()

        try:

            result = channel.queue_declare(
                queue=RECOVERY_EXECUTION_QUEUE,
                passive=True,
            )

            queue_name = result[0]
            message_count = result[1]
            consumer_count = result[2]

            print("Queue:", queue_name)
            print("Messages:", message_count)
            print("Consumers:", consumer_count)

            v.check(
                queue_name == RECOVERY_EXECUTION_QUEUE,
                "Execution queue exists in RabbitMQ",
            )

            v.check(
                consumer_count >= 1,
                "Execution worker connected",
            )

        finally:

            channel.close()


def verify_outbox_validation(
    v,
    *,
    task_id,
    payment_id,
    decision_id,
):

    print("\nOUTBOX IDENTITY VALIDATION")

    fixture = {
        "id": task_id,
        "task_name": EXECUTE_RECOVERY_TASK,
        "queue_name": RECOVERY_EXECUTION_QUEUE,
        "routing_key": RECOVERY_EXECUTION_ROUTING_KEY,
        "payload": {
            "payment_id": payment_id,
            "decision_id": str(decision_id),
        },
        "idempotency_key": (
            f"recovery_execution:{payment_id}"
        ),
        "status": "published",
    }

    def validate(record):

        validate_outbox_identity(
            record,
            task_id=task_id,
            payment_id=payment_id,
            decision_id=decision_id,
        )

    validate(
        SimpleNamespace(**fixture)
    )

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
        "payload": {
            "payment_id": "pay_invalid",
            "decision_id": str(decision_id),
        },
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

    invalid = deepcopy(fixture)

    invalid["payload"]["decision_id"] = str(
        uuid4()
    )

    v.rejects(
        lambda: validate(
            SimpleNamespace(**invalid)
        ),
        "Mismatched outbox decision rejected",
    )


async def verify_database(v, payment_id):

    print("\nDATABASE VERIFICATION")

    async with AsyncSessionLocal() as session:

        decision = await session.scalar(
            select(RecoveryDecision)
            .join(
                Payment,
                Payment.id == RecoveryDecision.payment_id,
            )
            .where(
                Payment.razorpay_payment_id == payment_id
            )
        )

        if decision is None:

            raise RuntimeError(
                "Recovery decision not found."
            )

        decision_id = decision.id

        v.check(
            decision.decision_status == "STOP_RETRY",
            "Known terminal recovery decision",
        )

        outbox = await (
            task_outbox_repository
            .get_by_idempotency_key(
                session,
                f"recovery_execution:{payment_id}",
            )
        )

        if outbox is None:

            raise RuntimeError(
                "Execution outbox not found."
            )

        task_id = outbox.id

        v.check(
            outbox.task_name == EXECUTE_RECOVERY_TASK,
            "Execution outbox task name",
        )

        v.check(
            outbox.queue_name == RECOVERY_EXECUTION_QUEUE,
            "Execution outbox queue",
        )

        v.check(
            outbox.routing_key
            == RECOVERY_EXECUTION_ROUTING_KEY,
            "Execution outbox routing key",
        )

        v.check(
            outbox.payload == {
                "payment_id": payment_id,
                "decision_id": str(decision_id),
            },
            "Execution outbox payload",
        )

        v.check(
            outbox.status == "published",
            "Execution outbox published",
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
                "Execution worker has not processed task."
            )

        v.check(
            task.task_name == EXECUTE_RECOVERY_TASK,
            "Task execution identity",
        )

        v.check(
            task.payment_id == payment_id,
            "Task payment identity",
        )

        v.check(
            task.status == "succeeded",
            "Execution task succeeded",
        )

        v.check(
            task.result_status == "STOPPED",
            "Execution task result stopped",
        )

        v.check(
            1 <= task.attempts <= MAX_EXECUTION_ATTEMPTS,
            "Execution attempts within limit",
        )

        v.check(
            task.lock_token is None,
            "Execution claim released",
        )

        v.check(
            task.locked_at is None,
            "Execution lock cleared",
        )

        v.check(
            task.completed_at is not None,
            "Execution completion recorded",
        )

        attempts = task.attempts

        repository = RecoveryExecutionRepository(
            session
        )

        execution = await repository.get_payload(
            payment_id=payment_id
        )

        if execution is None:

            raise RuntimeError(
                "Recovery execution record not found."
            )

        v.check(
            execution["decision_id"] == str(decision_id),
            "Stored execution decision identity",
        )

        v.check(
            execution["payment_id"] == payment_id,
            "Stored execution payment identity",
        )

        v.check(
            execution["execution_status"] == "STOPPED",
            "Stored execution stopped",
        )

        v.check(
            execution["effective_action"] == "STOP_RETRY",
            "Stored effective action",
        )

        v.check(
            execution["outstanding_amount_paise"] == 0,
            "Stored outstanding amount",
        )

        v.check(
            execution["payment_link"] is None,
            "No payment link persisted",
        )

        v.check(
            execution["earliest_execution_at"] is None,
            "No execution scheduled",
        )

        for field, expected in SAFETY_FLAGS.items():

            v.check(
                execution[field] == expected,
                f"Stored safety flag: {field}",
            )

        validate_worker_execution(
            execution,
            payment_id=payment_id,
            decision_id=decision_id,
        )

        v.check(
            True,
            "Worker execution payload validation",
        )

        count = await session.scalar(
            select(func.count(RecoveryExecution.id))
            .where(
                RecoveryExecution.decision_id == decision_id
            )
        )

        v.check(
            count == 1,
            "Exactly one execution for decision",
        )

        outbox_count = await session.scalar(
            select(func.count(TaskOutbox.id))
            .where(
                TaskOutbox.idempotency_key
                == f"recovery_execution:{payment_id}"
            )
        )

        v.check(
            outbox_count == 1,
            "Exactly one execution outbox",
        )

        await session.rollback()

        async with session.begin():

            duplicate = await (
                outbox_service.enqueue_recovery_execution(
                    session,
                    payment_id=payment_id,
                    decision_id=decision_id,
                )
            )

            v.check(
                duplicate.id == task_id,
                "Duplicate enqueue preserves task UUID",
            )

        print("\nSTORED EXECUTION")

        print("Task ID:", task_id)
        print("Decision ID:", decision_id)
        print("Execution ID:", execution["execution_id"])
        print("Attempts:", attempts)

    return {
        "task_id": task_id,
        "decision_id": decision_id,
        "execution": execution,
        "attempts": attempts,
    }


async def verify_cache(
    v,
    *,
    payment_id,
    execution,
):

    print("\nREDIS VERIFICATION")

    retrieved = await (
        recovery_execution_storage_service
        .get_execution(
            payment_id=payment_id
        )
    )

    v.check(
        retrieved["execution"] == execution,
        "Storage retrieval preserves execution",
    )

    cached = await (
        recovery_execution_cache.get_execution(
            payment_id=payment_id
        )
    )

    v.check(
        cached == execution,
        "Redis matches committed execution",
    )

    ttl = await recovery_execution_cache.get_ttl(
        payment_id=payment_id
    )

    print("Cache TTL:", ttl)

    v.check(
        ttl is not None and 0 < ttl <= 300,
        "Execution cache expiration",
    )

    for field, expected in SAFETY_FLAGS.items():

        invalid = deepcopy(execution)

        invalid[field] = (
            not expected
            if isinstance(expected, bool)
            else "APPROVED"
        )

        rejected = False

        try:

            await recovery_execution_cache.set_execution(
                payment_id=payment_id,
                execution=invalid,
            )

        except ValueError:

            rejected = True

        v.check(
            rejected,
            f"Unsafe cache value rejected: {field}",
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

    task_id = state["task_id"]
    decision_id = state["decision_id"]

    result = await execute_recovery_task(
        task_id=task_id,
        payment_id=payment_id,
        decision_id=decision_id,
    )

    v.check(
        result["status"] == "duplicate",
        "Duplicate worker delivery ignored",
    )

    invalid_requests = (
        {
            "task_id": uuid4(),
            "payment_id": payment_id,
            "decision_id": decision_id,
        },
        {
            "task_id": task_id,
            "payment_id": "pay_invalid",
            "decision_id": decision_id,
        },
        {
            "task_id": task_id,
            "payment_id": payment_id,
            "decision_id": uuid4(),
        },
    )

    for index, request in enumerate(
        invalid_requests,
        start=1,
    ):

        rejected = False

        try:

            await execute_recovery_task(
                **request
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
                task_id,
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

        repository = RecoveryExecutionRepository(
            session
        )

        execution = await repository.get_payload(
            payment_id=payment_id
        )

        v.check(
            execution == state["execution"],
            "Original execution record unchanged",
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
            )

            await verify_cache(
                v,
                payment_id=args.payment_id,
                execution=state["execution"],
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

    raise SystemExit(asyncio.run(main()))