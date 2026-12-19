"""Manage Celery worker lifecycle events."""

import logging
import platform
import sys

from celery.signals import (
    worker_init,
    worker_ready,
    worker_shutting_down,
    worker_shutdown,
)


logger = logging.getLogger(__name__)


@worker_init.connect
def on_worker_init(sender=None, **kwargs):

    logger.info(
        "Payment recovery worker initializing: "
        "platform=%s",
        platform.system(),
    )


@worker_ready.connect
def on_worker_ready(sender=None, **kwargs):

    logger.info(
        "Payment recovery worker ready: "
        "platform=%s",
        platform.system(),
    )


@worker_shutting_down.connect
def on_worker_shutting_down(
    sender=None,
    sig=None,
    how=None,
    exitcode=None,
    **kwargs,
):

    logger.info(
        "Worker shutdown requested: "
        "signal=%s mode=%s exitcode=%s",
        sig,
        how,
        exitcode,
    )


@worker_shutdown.connect
def on_worker_shutdown(sender=None, **kwargs):

    # Do not import ML artifacts into non-ML workers.
    runtime = sys.modules.get("app.ml.runtime")

    if runtime is not None:

        try:

            runtime.shutdown_ml_runtime()

        except Exception as error:

            logger.warning(
                "ML runtime cleanup failed: %s",
                type(error).__name__,
            )

    logger.info(
        "Payment recovery worker stopped"
    )