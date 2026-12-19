"""Define RabbitMQ exchanges, queues and routing keys."""

from kombu import Exchange, Queue


TASK_EXCHANGE_NAME = "payment_recovery.tasks"
DEAD_LETTER_EXCHANGE_NAME = "payment_recovery.dlx"

PAYMENT_PROCESSING_QUEUE = "payment.processing"
PAYMENT_DIAGNOSIS_QUEUE = "payment.diagnosis"
RECOVERY_DECISION_QUEUE = "recovery.decision"
RECOVERY_EXECUTION_QUEUE = "recovery.execution"
RECOVERY_FEEDBACK_QUEUE = "recovery.feedback"
DEAD_LETTER_QUEUE = "tasks.dead_letter"

PAYMENT_PROCESSING_ROUTING_KEY = "payment.processing"
PAYMENT_DIAGNOSIS_ROUTING_KEY = "payment.diagnosis"
RECOVERY_DECISION_ROUTING_KEY = "recovery.decision"
RECOVERY_EXECUTION_ROUTING_KEY = "recovery.execution"
RECOVERY_FEEDBACK_ROUTING_KEY = "recovery.feedback"
DEAD_LETTER_ROUTING_KEY = "tasks.dead_letter"

PROCESS_PAYMENT_FAILURE_TASK = (
    "app.tasks.payment_tasks.process_payment_failure"
)

DIAGNOSE_PAYMENT_TASK = (
    "app.tasks.diagnosis_tasks.diagnose_payment"
)

DECIDE_RECOVERY_TASK = (
    "app.tasks.recovery_decision_tasks.decide_recovery"
)

EXECUTE_RECOVERY_TASK = (
    "app.tasks.recovery_execution_tasks.execute_recovery"
)

PROCESS_RECOVERY_FEEDBACK_TASK = (
    "app.tasks.recovery_feedback_tasks.process_recovery_feedback"
)

task_exchange = Exchange(
    name=TASK_EXCHANGE_NAME,
    type="direct",
    durable=True,
    auto_delete=False,
)

dead_letter_exchange = Exchange(
    name=DEAD_LETTER_EXCHANGE_NAME,
    type="direct",
    durable=True,
    auto_delete=False,
)


def create_task_queue(
    queue_name: str,
    routing_key: str,
) -> Queue:

    return Queue(
        name=queue_name,
        exchange=task_exchange,
        routing_key=routing_key,
        durable=True,
        auto_delete=False,
        queue_arguments={
            "x-dead-letter-exchange": DEAD_LETTER_EXCHANGE_NAME,
            "x-dead-letter-routing-key": DEAD_LETTER_ROUTING_KEY,
        },
    )


payment_processing_queue = create_task_queue(
    PAYMENT_PROCESSING_QUEUE,
    PAYMENT_PROCESSING_ROUTING_KEY,
)

payment_diagnosis_queue = create_task_queue(
    PAYMENT_DIAGNOSIS_QUEUE,
    PAYMENT_DIAGNOSIS_ROUTING_KEY,
)

recovery_decision_queue = create_task_queue(
    RECOVERY_DECISION_QUEUE,
    RECOVERY_DECISION_ROUTING_KEY,
)

recovery_execution_queue = create_task_queue(
    RECOVERY_EXECUTION_QUEUE,
    RECOVERY_EXECUTION_ROUTING_KEY,
)

recovery_feedback_queue = create_task_queue(
    RECOVERY_FEEDBACK_QUEUE,
    RECOVERY_FEEDBACK_ROUTING_KEY,
)

dead_letter_queue = Queue(
    name=DEAD_LETTER_QUEUE,
    exchange=dead_letter_exchange,
    routing_key=DEAD_LETTER_ROUTING_KEY,
    durable=True,
    auto_delete=False,
)

TASK_QUEUES = (
    payment_processing_queue,
    payment_diagnosis_queue,
    recovery_decision_queue,
    recovery_execution_queue,
    recovery_feedback_queue,
)

TASK_ROUTES = {
    PROCESS_PAYMENT_FAILURE_TASK: {
        "queue": PAYMENT_PROCESSING_QUEUE,
        "exchange": TASK_EXCHANGE_NAME,
        "routing_key": PAYMENT_PROCESSING_ROUTING_KEY,
    },
    DIAGNOSE_PAYMENT_TASK: {
        "queue": PAYMENT_DIAGNOSIS_QUEUE,
        "exchange": TASK_EXCHANGE_NAME,
        "routing_key": PAYMENT_DIAGNOSIS_ROUTING_KEY,
    },
    DECIDE_RECOVERY_TASK: {
        "queue": RECOVERY_DECISION_QUEUE,
        "exchange": TASK_EXCHANGE_NAME,
        "routing_key": RECOVERY_DECISION_ROUTING_KEY,
    },
    EXECUTE_RECOVERY_TASK: {
        "queue": RECOVERY_EXECUTION_QUEUE,
        "exchange": TASK_EXCHANGE_NAME,
        "routing_key": RECOVERY_EXECUTION_ROUTING_KEY,
    },
    PROCESS_RECOVERY_FEEDBACK_TASK: {
        "queue": RECOVERY_FEEDBACK_QUEUE,
        "exchange": TASK_EXCHANGE_NAME,
        "routing_key": RECOVERY_FEEDBACK_ROUTING_KEY,
    },
}