"""Provide common background task execution settings."""

import logging

from celery import Task
from celery.exceptions import Reject

from app.tasks.retry_policy import MAX_DELIVERY_RETRIES


logger = logging.getLogger(__name__)


class BasePaymentTask(Task):

    abstract = True

    acks_late = True

    reject_on_worker_lost = True

    acks_on_failure_or_timeout = True

    ignore_result = True

    max_retries = MAX_DELIVERY_RETRIES

    def reject_permanently(
        self,
        reason: str,
    ) -> None:

        logger.error(
            "Task permanently rejected: "
            "task_id=%s reason=%s",
            self.request.id,
            reason,
        )

        raise Reject(
            reason,
            requeue=False,
        )

    def on_failure(
        self,
        exc,
        task_id,
        args,
        kwargs,
        einfo,
    ):

        logger.error(
            "Background task failed: "
            "task_id=%s error=%s",
            task_id,
            type(exc).__name__,
        )

        super().on_failure(
            exc,
            task_id,
            args,
            kwargs,
            einfo,
        )