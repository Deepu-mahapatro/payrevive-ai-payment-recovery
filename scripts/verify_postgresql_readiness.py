"""Verifies PostgreSQL structure, integrity and API readiness."""

import asyncio
import ssl
from pathlib import Path

from sqlalchemy import text

from app.core.config import get_api_settings
from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]

EXPECTED_TABLES = {
    "orders": 12,
    "payments": 21,
    "webhook_events": 13,
}

EXPECTED_APIS = {
    ("GET", "/health"),
    ("POST", "/api/v1/orders"),
    ("GET", "/api/v1/orders"),
    ("GET", "/api/v1/orders/{order_id}"),
    ("GET", "/api/v1/orders/{order_id}/payments"),
    ("GET", "/api/v1/payments"),
    ("GET", "/api/v1/payments/{payment_id}"),
    ("POST", "/api/v1/payments/verify"),
    ("POST", "/api/v1/webhooks/razorpay"),
}

results: list[tuple[str, bool]] = []


def check(condition: bool, description: str) -> None:
    """Records and displays a verification result."""

    passed = bool(condition)

    results.append((description, passed))

    status = "PASSED" if passed else "FAILED"

    print(f"{len(results)}. {description}: {status}")


def verify_ssl_certificate() -> None:
    """Verifies the local SSL certificate."""

    certificate_path = (
        PROJECT_ROOT
        / "certificates"
        / "supabase-ca.crt"
    )

    check(
        certificate_path.is_file(),
        "SSL certificate exists",
    )

    check(
        certificate_path.is_file()
        and certificate_path.stat().st_size > 0,
        "SSL certificate is not empty",
    )

    try:
        context = ssl.create_default_context()

        context.load_verify_locations(
            cafile=str(certificate_path)
        )

        certificate_valid = True

    except (OSError, ssl.SSLError):
        certificate_valid = False

    check(
        certificate_valid,
        "SSL certificate can be loaded",
    )


async def verify_database() -> None:
    """Verifies database structure and record integrity."""

    async with AsyncSessionLocal() as session:

        # Prevent accidental database modifications.
        await session.execute(
            text("SET TRANSACTION READ ONLY")
        )

        # Verify database connectivity.
        connection_result = await session.scalar(
            text("SELECT 1")
        )

        check(
            connection_result == 1,
            "PostgreSQL connectivity",
        )

        # Verify database table structure.
        result = await session.execute(
            text("""
                SELECT
                    table_name,
                    COUNT(*) AS column_count
                FROM information_schema.columns
                WHERE table_schema = 'public'
                AND table_name IN (
                    'orders',
                    'payments',
                    'webhook_events'
                )
                GROUP BY table_name
            """)
        )

        actual_tables = {
            row.table_name: row.column_count
            for row in result
        }

        for table_name, column_count in EXPECTED_TABLES.items():

            check(
                actual_tables.get(table_name) == column_count,
                f"{table_name} table structure",
            )

        # Verify Alembic migration revision.
        result = await session.execute(
            text("""
                SELECT version_num
                FROM public.alembic_version
            """)
        )

        revisions = result.scalars().all()

        check(
            len(revisions) == 1 and bool(revisions[0]),
            "Alembic revision recorded",
        )

        # Verify Row Level Security.
        result = await session.execute(
            text("""
                SELECT
                    tablename,
                    rowsecurity
                FROM pg_tables
                WHERE schemaname = 'public'
                AND tablename IN (
                    'orders',
                    'payments',
                    'webhook_events',
                    'alembic_version'
                )
            """)
        )

        rls_mapping = {
            row.tablename: row.rowsecurity
            for row in result
        }

        check(
            len(rls_mapping) == 4
            and all(rls_mapping.values()),
            "Row Level Security enabled",
        )

        # Verify restricted public API role privileges.
        exposed_privileges = await session.scalar(
            text("""
                SELECT COUNT(*)
                FROM (
                    SELECT
                        roles.role_name,
                        tables.table_name,
                        privileges.privilege_name
                    FROM (
                        VALUES
                            ('anon'),
                            ('authenticated')
                    ) AS roles(role_name)
                    CROSS JOIN (
                        VALUES
                            ('orders'),
                            ('payments'),
                            ('webhook_events'),
                            ('alembic_version')
                    ) AS tables(table_name)
                    CROSS JOIN (
                        VALUES
                            ('SELECT'),
                            ('INSERT'),
                            ('UPDATE'),
                            ('DELETE'),
                            ('TRUNCATE'),
                            ('REFERENCES'),
                            ('TRIGGER')
                    ) AS privileges(privilege_name)
                    WHERE has_table_privilege(
                        roles.role_name,
                        'public.' || tables.table_name,
                        privileges.privilege_name
                    )
                ) AS exposed
            """)
        )

        check(
            exposed_privileges == 0,
            "Public API role privileges restricted",
        )

        # Verify duplicate Razorpay identifiers.
        duplicate_queries = {
            "orders": """
                SELECT COUNT(*) -
                    COUNT(DISTINCT razorpay_order_id)
                FROM public.orders
            """,
            "payments": """
                SELECT COUNT(*) -
                    COUNT(DISTINCT razorpay_payment_id)
                FROM public.payments
            """,
            "webhook_events": """
                SELECT COUNT(*) -
                    COUNT(DISTINCT event_id)
                FROM public.webhook_events
            """,
        }

        for table_name, query in duplicate_queries.items():

            duplicates = await session.scalar(
                text(query)
            )

            check(
                duplicates == 0,
                f"{table_name} duplicate check",
            )

        # Verify order-payment relationships.
        orphan_payments = await session.scalar(
            text("""
                SELECT COUNT(*)
                FROM public.payments AS p
                LEFT JOIN public.orders AS o
                    ON p.order_id = o.id
                WHERE p.order_id IS NOT NULL
                AND o.id IS NULL
            """)
        )

        check(
            orphan_payments == 0,
            "Payment-order relationships",
        )

        # Verify order amount consistency.
        invalid_orders = await session.scalar(
            text("""
                SELECT COUNT(*)
                FROM public.orders
                WHERE amount <= 0
                OR amount_paid < 0
                OR amount_due < 0
                OR amount_paid + amount_due <> amount
                OR (
                    status = 'paid'
                    AND (
                        amount_paid <> amount
                        OR amount_due <> 0
                    )
                )
            """)
        )

        check(
            invalid_orders == 0,
            "Order amount consistency",
        )

        # Verify payment amount consistency.
        invalid_payments = await session.scalar(
            text("""
                SELECT COUNT(*)
                FROM public.payments
                WHERE amount <= 0
            """)
        )

        check(
            invalid_payments == 0,
            "Payment amount consistency",
        )

        # Verify payment capture status consistency.
        invalid_capture = await session.scalar(
            text("""
                SELECT COUNT(*)
                FROM public.payments
                WHERE (
                    status IN ('captured', 'refunded')
                    AND captured IS NOT TRUE
                )
                OR (
                    status IN (
                        'created',
                        'authorized',
                        'failed'
                    )
                    AND captured IS NOT FALSE
                )
            """)
        )

        check(
            invalid_capture == 0,
            "Payment capture consistency",
        )

        # Verify webhook processing statuses.
        invalid_events = await session.scalar(
            text("""
                SELECT COUNT(*)
                FROM public.webhook_events
                WHERE processing_status NOT IN (
                    'received',
                    'processing',
                    'processed',
                    'failed',
                    'ignored'
                )
            """)
        )

        check(
            invalid_events == 0,
            "Webhook processing status consistency",
        )

        # Verify webhook SHA-256 hash format.
        invalid_hashes = await session.scalar(
            text("""
                SELECT COUNT(*)
                FROM public.webhook_events
                WHERE payload_hash
                    !~ '^[a-f0-9]{64}$'
            """)
        )

        check(
            invalid_hashes == 0,
            "Webhook payload hash format",
        )

        # Display current database record counts.
        result = await session.execute(
            text("""
                SELECT
                    'orders' AS table_name,
                    COUNT(*) AS total
                FROM public.orders

                UNION ALL

                SELECT
                    'payments',
                    COUNT(*)
                FROM public.payments

                UNION ALL

                SELECT
                    'webhook_events',
                    COUNT(*)
                FROM public.webhook_events
            """)
        )

        print("\nDATABASE RECORD COUNTS")
        print("-" * 60)

        for row in result:
            print(f"{row.table_name}: {row.total}")

        # Display failed or incomplete webhook events.
        result = await session.execute(
            text("""
                SELECT
                    processing_status,
                    COUNT(*) AS total
                FROM public.webhook_events
                WHERE processing_status IN (
                    'received',
                    'processing',
                    'failed'
                )
                GROUP BY processing_status
                ORDER BY processing_status
            """)
        )

        incomplete_events = result.all()

        print("\nWEBHOOK EVENTS REQUIRING REVIEW")
        print("-" * 60)

        if incomplete_events:

            for row in incomplete_events:

                print(
                    f"{row.processing_status}: "
                    f"{row.total}"
                )

        else:
            print("None")

        # End the read-only transaction.
        await session.rollback()


def verify_api_registration() -> None:
    """Verifies registered FastAPI operations."""

    from app.main import app

    openapi_schema = app.openapi()

    registered_apis = set()

    for path, operations in openapi_schema.get(
        "paths", {}
    ).items():

        for method in operations:

            if method.upper() in {
                "GET",
                "POST",
                "PUT",
                "PATCH",
                "DELETE",
            }:

                registered_apis.add(
                    (method.upper(), path)
                )

    missing_apis = EXPECTED_APIS - registered_apis

    check(
        not missing_apis,
        "All nine expected REST APIs registered",
    )

    if missing_apis:

        print("\nMISSING API OPERATIONS")
        print("-" * 60)

        for method, path in sorted(missing_apis):
            print(f"{method} {path}")

    print("\nREGISTERED API OPERATIONS")
    print("-" * 60)

    for method, path in sorted(registered_apis):
        print(f"{method:6} {path}")


async def main() -> None:
    """Runs final PostgreSQL readiness verification."""

    print("=" * 60)
    print("POSTGRESQL READINESS VERIFICATION")
    print("=" * 60)

    results.clear()

    try:

        settings = get_api_settings()

        # Restrict verification to non-production environments.
        if settings.app_environment not in {
            "development",
            "testing",
        }:

            raise RuntimeError(
                "Run this verification only in "
                "development or testing."
            )

        verify_ssl_certificate()

        check(
            settings.database_ssl is True,
            "Database SSL enabled",
        )

        await verify_database()

        verify_api_registration()

    except Exception as exc:

        check(
            False,
            f"Verification execution ({type(exc).__name__})",
        )

        raise

    finally:

        await close_database_connection()

        passed = sum(
            1 for _, status in results
            if status
        )

        failed = len(results) - passed

        print("\n" + "=" * 60)
        print("FINAL VERIFICATION SUMMARY")
        print("=" * 60)

        print(f"Total checks: {len(results)}")
        print(f"Passed: {passed}")
        print(f"Failed: {failed}")

        if failed:

            print("PostgreSQL readiness: FAILED")

            for description, status in results:

                if not status:
                    print(f"FAILED: {description}")

        else:

            print(
                "PostgreSQL automated readiness "
                "checks: PASSED"
            )

        print("Database connections released.")

    if any(
        not status for _, status in results
    ):
        raise SystemExit(1)


if __name__ == "__main__":

    asyncio.run(main())