"""Configures application logging."""

import logging


def configure_logging() -> None:

    logger = logging.getLogger("app")

    logger.setLevel(logging.INFO)

    # Prevent duplicate log handlers.
    if not logger.handlers:

        handler = logging.StreamHandler()

        formatter = logging.Formatter(
            fmt=(
                "%(asctime)s | "
                "%(levelname)s | "
                "%(name)s | "
                "%(message)s"
            ),
            datefmt="%Y-%m-%d %H:%M:%S",
        )

        handler.setFormatter(formatter)

        logger.addHandler(handler)

    logger.propagate = False