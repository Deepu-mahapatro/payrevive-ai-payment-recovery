"""Configure the Celery application with RabbitMQ."""

# PayRevive worker environment initialization
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(
    Path(__file__).resolve().parents[2] / ".env",
    override=False,
)


from celery import Celery

from app.messaging.broker_config import get_broker_settings
from app.messaging.queue_config import (
    TASK_EXCHANGE_NAME,
    PAYMENT_PROCESSING_QUEUE,
    PAYMENT_PROCESSING_ROUTING_KEY,
    TASK_QUEUES,
    TASK_ROUTES,
)

from app.workers.worker_config import WORKER_CONFIG
settings = get_broker_settings()


if not settings.rabbitmq_enabled:
    raise RuntimeError("RabbitMQ messaging is disabled")


# Initialize Celery
celery_app = Celery(
    "payment_recovery",
    broker=settings.broker_url,
)


# Configure Celery
celery_app.conf.update(

    # Message serialization
    task_serializer=settings.celery_task_serializer,
    result_serializer=settings.celery_result_serializer,
    accept_content=["json"],

    # Time configuration
    timezone=settings.celery_timezone,
    enable_utc=True,

    # Result configuration
    result_backend=None,
    task_ignore_result=settings.celery_task_ignore_result,

    # Queue configuration
    task_queues=TASK_QUEUES,
    task_routes=TASK_ROUTES,

    task_default_queue=PAYMENT_PROCESSING_QUEUE,
    task_default_exchange=TASK_EXCHANGE_NAME,
    task_default_exchange_type="direct",
    task_default_routing_key=PAYMENT_PROCESSING_ROUTING_KEY,

    # Prevent accidental queue creation
    task_create_missing_queues=False,

    # Persistent message delivery
    task_default_delivery_mode=2,

    # Broker connection configuration
    broker_connection_retry=True,
    broker_connection_retry_on_startup=(
        settings.celery_broker_connection_retry_on_startup
    ),
    broker_connection_max_retries=10,
    broker_connection_timeout=5,
    broker_heartbeat=30,

    # Publisher confirmations
    broker_transport_options={
        "confirm_publish": True,
    },

    # Worker configuration
    worker_prefetch_multiplier=(
        settings.celery_worker_prefetch_multiplier
    ),

    # Worker monitoring
    worker_send_task_events=True,
    task_send_sent_event=True,
)

# Apply worker execution settings
celery_app.conf.update(WORKER_CONFIG)

# Register background task modules.
celery_app.conf.imports = (
    "app.tasks.payment_tasks",
    "app.tasks.diagnosis_tasks",
    "app.tasks.recovery_decision_tasks",
    "app.tasks.recovery_execution_tasks",
    "app.tasks.recovery_feedback_tasks",
    "app.workers.worker_lifecycle",
)