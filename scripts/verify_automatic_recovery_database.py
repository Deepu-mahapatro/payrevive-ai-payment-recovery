import asyncio

from sqlalchemy import text

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)


async def main():

    try:

        async with AsyncSessionLocal() as session:

            for name in (
                "automatic_test_recoveries",
                "automatic_test_posteriors",
                "unified_test_recovery_summary",
            ):

                result = await session.execute(
                    text("SELECT to_regclass(:name)"),
                    {"name": name},
                )

                assert result.scalar() is not None, name

                print(f"{name}: PASSED")

            result = await session.execute(
                text("""
                    SELECT
                        original_payment_id,
                        status,
                        recovered_amount_paise,
                        remaining_amount_paise
                    FROM unified_test_recovery_summary
                    WHERE status = 'VERIFIED'
                """)
            )

            for row in result.mappings():

                assert row["remaining_amount_paise"] == 0

                print(
                    row["original_payment_id"],
                    row["status"],
                    "Recovered:",
                    row["recovered_amount_paise"] / 100,
                    "Outstanding:",
                    row["remaining_amount_paise"] / 100,
                )

            result = await session.execute(
                text("""
                    SELECT COUNT(*)
                    FROM automatic_test_recoveries
                    WHERE environment <> 'TEST'
                """)
            )

            assert result.scalar_one() == 0

            print("Test Mode isolation: PASSED")
            print("FINAL DATABASE VERIFICATION: PASSED")

    finally:
        await close_database_connection()


if __name__ == "__main__":
    asyncio.run(main())
