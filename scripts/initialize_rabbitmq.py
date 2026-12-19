"""Initialize durable RabbitMQ messaging resources."""

from app.messaging.queue_config import (
    task_exchange,
    dead_letter_exchange,
    dead_letter_queue,
    TASK_QUEUES,
)

from app.workers.celery_app import celery_app


def main():

    print("INITIALIZING RABBITMQ")

    with celery_app.connection_for_write() as connection:

        connection.connect()

        channel = connection.channel()

        try:

            for exchange in (
                task_exchange,
                dead_letter_exchange,
            ):

                exchange(channel).declare()

                print(
                    f"[PASSED] Exchange: {exchange.name}"
                )

            for queue in (
                dead_letter_queue,
                *TASK_QUEUES,
            ):

                queue(channel).declare()

                print(
                    f"[PASSED] Queue: {queue.name}"
                )

        finally:

            channel.close()

    print("\nRabbitMQ initialization successful.")

    return 0


if __name__ == "__main__":

    raise SystemExit(main())