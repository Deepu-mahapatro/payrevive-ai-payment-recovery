"""Centralized application configuration."""

import json

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


from app.core.constants import (
    APPLICATION_NAME,
    RANDOM_STATE,
    SIMULATION_ONLY,
    AUTOMATIC_PAYMENT_RETRY_ALLOWED,
    EXECUTION_AUTHORIZED,
    DEPLOYMENT_STATUS,
)

from app.core.paths import (
    PROJECT_ROOT,
    CALIBRATION_CONFIG_PATH,
    CONFIDENCE_POLICY_PATH,
)

from app.core.exceptions import (
    ConfigurationError,
    ArtifactNotFoundError,
)


def load_json_config(path: Path) -> dict[str, Any]:
    """Load and validate a JSON configuration file."""

    if not path.is_file():
        raise ArtifactNotFoundError(
            f"Configuration file not found: {path}"
        )

    try:

        with path.open("r", encoding="utf-8") as file:
            config = json.load(file)

    except (OSError, ValueError) as error:

        raise ConfigurationError(
            f"Unable to load configuration: {path}"
        ) from error

    if not isinstance(config, dict):

        raise ConfigurationError(
            f"Expected a JSON object: {path}"
        )

    return config


@dataclass(frozen=True, slots=True)
class ApplicationConfig:
    """Application-wide configuration."""

    application_name: str = APPLICATION_NAME

    project_root: Path = PROJECT_ROOT

    random_state: int = RANDOM_STATE

    simulation_only: bool = SIMULATION_ONLY

    automatic_payment_retry_allowed: bool = (
        AUTOMATIC_PAYMENT_RETRY_ALLOWED
    )

    execution_authorized: bool = EXECUTION_AUTHORIZED

    deployment_status: str = DEPLOYMENT_STATUS


@dataclass(frozen=True, slots=True)
class ModelConfig:
    """Configuration derived from saved model artifacts."""

    model_version: str

    calibration_version: str

    calibration_method: str

    number_of_classes: int

    confidence_policy_version: str


def load_model_config() -> ModelConfig:
    """Load model settings from verified configurations."""

    calibration = load_json_config(
        CALIBRATION_CONFIG_PATH
    )

    confidence = load_json_config(
        CONFIDENCE_POLICY_PATH
    )

    try:

        config = ModelConfig(
            model_version=calibration[
                "model_version"
            ],
            calibration_version=calibration[
                "calibration_version"
            ],
            calibration_method=calibration[
                "selected_method"
            ],
            number_of_classes=calibration[
                "number_of_classes"
            ],
            confidence_policy_version=confidence[
                "policy_version"
            ],
        )

        if (
            confidence["model_version"]
            != config.model_version
        ):

            raise ConfigurationError(
                "Model version mismatch"
            )

        if (
            confidence["calibration_version"]
            != config.calibration_version
        ):

            raise ConfigurationError(
                "Calibration version mismatch"
            )

        if (
            confidence["calibration_method"]
            != config.calibration_method
        ):

            raise ConfigurationError(
                "Calibration method mismatch"
            )

    except KeyError as error:

        raise ConfigurationError(
            f"Missing configuration field: {error}"
        ) from error

    return config


def get_application_config() -> ApplicationConfig:
    """Return the application configuration."""

    return ApplicationConfig()


class APISettings(BaseSettings):
    """Backend settings loaded from environment variables."""

    # Application configuration

    app_name: str = APPLICATION_NAME

    app_version: str = "1.0.0"

    app_environment: Literal[
        "development",
        "testing",
        "production",
    ] = "development"

    app_debug: bool = False

    api_prefix: str = "/api/v1"

    app_host: str = "127.0.0.1"

    app_port: int = 8000

    test_verification_order_id: str = ""

    # Razorpay configuration

    razorpay_webhook_secret: SecretStr = SecretStr("")

    razorpay_account_id: str = ""

    webhook_max_body_size: int = Field(
        default=1048576,
        gt=0,
        le=5242880,
    )

    # Redis connection and cache settings

    redis_url: SecretStr = SecretStr(
        "redis://127.0.0.1:6379/0"
    )

    redis_enabled: bool = True

    redis_max_connections: int = Field(
        default=20,
        ge=1,
        le=100,
    )

    redis_socket_timeout: float = Field(
        default=5.0,
        gt=0,
    )

    redis_connect_timeout: float = Field(
        default=5.0,
        gt=0,
    )

    redis_health_check_interval: int = Field(
        default=30,
        ge=0,
    )

    redis_default_ttl: int = Field(
        default=300,
        gt=0,
    )

    # PostgreSQL database settings

    database_url: SecretStr = SecretStr("")

    database_echo: bool = False

    # Database connection pool settings

    database_pool_size: int = Field(
        default=2,
        ge=1,
        le=50,
    )

    database_max_overflow: int = Field(
        default=1,
        ge=0,
        le=50,
    )

    database_pool_timeout: int = Field(
        default=60,
        gt=0,
    )

    database_pool_recycle: int = Field(
        default=900,
        gt=0,
    )

    # Database connection security and timeout

    database_connect_timeout: int = Field(
        default=30,
        gt=0,
    )

    database_ssl: bool = True

    # Redis URL validation

    @field_validator("redis_url")
    @classmethod
    def validate_redis_url(
        cls,
        value: SecretStr,
    ) -> SecretStr:

        try:

            parsed = urlsplit(
                value.get_secret_value()
            )

            if parsed.scheme not in {
                "redis",
                "rediss",
            }:

                raise ValueError

            if not parsed.hostname:

                raise ValueError

            if parsed.port is not None:

                if not 1 <= parsed.port <= 65535:

                    raise ValueError

            if parsed.path not in {"", "/"}:

                database = parsed.path.lstrip("/")

                if not database.isdigit():

                    raise ValueError

        except ValueError:

            raise ValueError(
                "Invalid Redis connection URL."
            ) from None

        return value

    # PostgreSQL URL validation

    @field_validator("database_url")
    @classmethod
    def validate_database_url(
        cls,
        value: SecretStr,
    ) -> SecretStr:

        database_url = value.get_secret_value()

        # Allow application settings to load before
        # database initialization.

        if not database_url:

            return value

        try:

            from sqlalchemy.engine import make_url
            parsed_url = make_url(database_url)

        except Exception:

            raise ValueError(
                "Invalid database connection URL."
            ) from None

        if parsed_url.drivername != "postgresql+asyncpg":

            raise ValueError(
                "DATABASE_URL must use postgresql+asyncpg."
            )

        if not all([
            parsed_url.username,
            parsed_url.password,
            parsed_url.host,
            parsed_url.database,
        ]):

            raise ValueError(
                "Database connection credentials are incomplete."
            )

        return value

    # Environment configuration

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


@lru_cache(maxsize=1)
def get_api_settings() -> APISettings:
    """Return the reusable application settings instance."""

    return APISettings()