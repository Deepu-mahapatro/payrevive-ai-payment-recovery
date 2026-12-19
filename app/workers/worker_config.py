"""Configure Celery worker execution settings."""

from app.messaging.queue_config import PAYMENT_PROCESSING_QUEUE


WORKER_CONFIG = {

    # Local Windows development
    "worker_pool": "solo",
    "worker_concurrency": 1,

    # Task execution settings
    "task_acks_late": True,
    "task_reject_on_worker_lost": True,

    # Worker behavior
    "worker_prefetch_multiplier": 1,
    "worker_enable_remote_control": True,

    # Worker monitoring
    "worker_send_task_events": True,

    # Default queue
    "task_default_queue": PAYMENT_PROCESSING_QUEUE,
}