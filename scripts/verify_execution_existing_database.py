"""Verify recovery execution storage without modifying records."""

import asyncio

from sqlalchemy import text

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.db.models.recovery_execution import RecoveryExecution


async def main():

    try:

        async with AsyncSessionLocal() as session:

            columns = await session.execute(text("""
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = 'recovery_executions'
            """))

            actual = set(columns.scalars().all())

            expected = set(
                RecoveryExecution.__table__.columns.keys()
            )

            assert actual == expected, "Database schema mismatch"

            print("[PASSED] Database columns match ORM")

            constraints = await session.execute(text("""
                SELECT contype::text, COUNT(*)
                FROM pg_constraint
                WHERE conrelid =
                    'public.recovery_executions'::regclass
                GROUP BY contype
            """))

            counts = dict(constraints.all())

            print("Constraints:", counts)

            assert counts.get("p") == 1
            assert counts.get("f") == 2
            assert counts.get("u") == 2
            assert counts.get("c", 0) >= 21

            print("[PASSED] Database constraint counts")

            rls = await session.scalar(text("""
                SELECT relrowsecurity
                FROM pg_class
                WHERE oid =
                    'public.recovery_executions'::regclass
            """))

            assert rls is True

            print("[PASSED] Row-level security enabled")

            total = await session.scalar(text("""
                SELECT COUNT(*)
                FROM recovery_executions
            """))

            unsafe = await session.scalar(text("""
                SELECT COUNT(*)
                FROM recovery_executions
                WHERE simulation_only IS DISTINCT FROM TRUE
                   OR execution_authorized IS DISTINCT FROM FALSE
                   OR execution_performed IS DISTINCT FROM FALSE
                   OR gateway_called IS DISTINCT FROM FALSE
                   OR customer_contacted IS DISTINCT FROM FALSE
                   OR payment_link_created IS DISTINCT FROM FALSE
                   OR automatic_payment_retry_allowed
                      IS DISTINCT FROM FALSE
                   OR learning_allowed IS DISTINCT FROM FALSE
            """))

            print("Existing execution records:", total)
            print("Unsafe execution records:", unsafe)

            assert unsafe == 0

            print("[PASSED] Existing execution safety")

            statuses = await session.execute(text("""
                SELECT execution_status, COUNT(*)
                FROM recovery_executions
                GROUP BY execution_status
                ORDER BY execution_status
            """))

            print("\nEXECUTION STATUS DISTRIBUTION")

            for status, count in statuses.all():
                print(status, ":", count)

            print("\n[PASSED] No database records modified")
            print("FINAL STATUS: PASSED")

    finally:

        await close_database_connection()


if __name__ == "__main__":
    asyncio.run(main())
