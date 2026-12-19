"""Publish Celery tasks with RabbitMQ confirmations."""

import uuid
from typing import Any

from kombu import Producer

from app.messaging.queue_config import (
    TASK_ROUTES,
    TASK_EXCHANGE_NAME,
)
from app.workers.celery_app import celery_app


class PublicationError(RuntimeError):
    pass


class RabbitMQPublisher:

    def publish_task(
        self,
        *,
        task_id: uuid.UUID,
        task_name: str,
        queue_name: str,
        routing_key: str,
        payload: dict[str, Any],
    ) -> str:

        route = TASK_ROUTES.get(task_name)

        if route is None:
            raise PublicationError(
                "Unsupported task name"
            )

        if queue_name != route["queue"]:
            raise PublicationError(
                "Unsupported task queue"
            )

        if routing_key != route["routing_key"]:
            raise PublicationError(
                "Unsupported routing key"
            )

        returned_messages = []

        def on_return(*args, **kwargs):
            returned_messages.append(True)

        with celery_app.connection_for_write() as connection:

            connection.connect()

            channel = connection.channel()

            try:

                producer = Producer(
                    channel,
                    serializer="json",
                    on_return=on_return,
                )

                result = celery_app.send_task(
                    name=task_name,
                    task_id=str(task_id),
                    kwargs=payload,
                    queue=queue_name,
                    exchange=TASK_EXCHANGE_NAME,
                    routing_key=routing_key,
                    serializer="json",
                    delivery_mode=2,
                    ignore_result=True,
                    producer=producer,
                    mandatory=True,
                    retry=False,
                    timeout=10,
                    confirm_timeout=10,
                )

                if returned_messages:
                    raise PublicationError(
                        "RabbitMQ returned an unroutable message"
                    )

                return result.id

            finally:

                channel.close()


rabbitmq_publisher = RabbitMQPublisher()