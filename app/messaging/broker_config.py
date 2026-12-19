"""Manage RabbitMQ and Celery configuration."""

from functools import lru_cache
from typing import Literal
from urllib.parse import quote

from pydantic import Field, SecretStr
from pydantic_settings import (
    BaseSettings,
    SettingsConfigDict,
)

from app.core.paths import PROJECT_ROOT


class BrokerSettings(BaseSettings):
    """RabbitMQ and Celery application settings."""

    rabbitmq_host: str = "127.0.0.1"

    rabbitmq_port: int = Field(
        default=5672,
        ge=1,
        le=65535,
    )

    rabbitmq_username: str = Field(
        min_length=1,
    )

    rabbitmq_password: SecretStr = Field(
        min_length=1,
    )

    rabbitmq_vhost: str = Field(
        default="payment_recovery",
        min_length=1,
    )

    rabbitmq_enabled: bool = True

    celery_task_serializer: Literal["json"] = "json"

    celery_result_serializer: Literal["json"] = "json"

    celery_timezone: str = "UTC"

    celery_task_ignore_result: bool = True

    celery_worker_prefetch_multiplier: int = Field(
        default=1,
        ge=1,
        le=100,
    )

    celery_broker_connection_retry_on_startup: bool = True

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        hide_input_in_errors=True,
    )

    @property
    def broker_url(self) -> str:
        """Build the authenticated RabbitMQ connection URL."""

        username = quote(
            self.rabbitmq_username,
            safe="",
        )

        password = quote(
            self.rabbitmq_password.get_secret_value(),
            safe="",
        )

        vhost = quote(
            self.rabbitmq_vhost,
            safe="",
        )

        return (
            f"amqp://{username}:{password}"
            f"@{self.rabbitmq_host}:{self.rabbitmq_port}"
            f"/{vhost}"
        )


@lru_cache(maxsize=1)
def get_broker_settings() -> BrokerSettings:
    """Return cached messaging configuration."""

    return BrokerSettings()