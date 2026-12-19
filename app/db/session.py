"""Manages asynchronous PostgreSQL connections and database sessions."""

import ssl
from collections.abc import AsyncGenerator
from pathlib import Path
import certifi

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_api_settings
from app.core.exceptions import ConfigurationError


settings = get_api_settings()

database_url = settings.database_url.get_secret_value()

# Ensure database credentials are configured.
if not database_url:
    raise ConfigurationError(
        "DATABASE_URL is not configured."
    )

# Require encrypted database connections.
if not settings.database_ssl:
    raise ConfigurationError(
        "Database SSL must be enabled."
    )
    
# Locate the official Supabase CA certificate.
project_root = Path(__file__).resolve().parents[2]

certificate_path = (
    project_root / "certificates" / "supabase-ca.crt"
)

# Ensure the trusted certificate exists.
if not certificate_path.is_file():
    raise ConfigurationError(
        "Supabase CA certificate file is missing."
    )

# Load trusted public CA certificates.
ssl_context = ssl.create_default_context(
    cafile=certifi.where()
)

# Add the official Supabase CA certificate.
ssl_context.load_verify_locations(
    cafile=str(certificate_path)
)

# Enforce secure TLS connections.
ssl_context.minimum_version = ssl.TLSVersion.TLSv1_2
ssl_context.check_hostname = True
ssl_context.verify_mode = ssl.CERT_REQUIRED

# Create the asynchronous database engine.
engine = create_async_engine(
    database_url,
    echo=settings.database_echo,
    pool_size=settings.database_pool_size,
    max_overflow=settings.database_max_overflow,
    pool_timeout=settings.database_pool_timeout,
    pool_recycle=settings.database_pool_recycle,
    pool_pre_ping=True,
    hide_parameters=True,
    connect_args={
        "ssl": ssl_context,
        "timeout": settings.database_connect_timeout,
    },
)


# Create a reusable database session factory.
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Provide a database session and release it after use."""

    async with AsyncSessionLocal() as session:
        try:
            yield session

        except Exception:
            await session.rollback()
            raise


async def check_database_connection() -> bool:
    """Verify that PostgreSQL accepts database queries."""

    async with engine.connect() as connection:
        result = await connection.execute(
            text("SELECT 1")
        )

        return result.scalar_one() == 1


async def close_database_connection() -> None:
    """Release database connections during application shutdown."""

    await engine.dispose()