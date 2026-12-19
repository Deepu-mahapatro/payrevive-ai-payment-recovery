"""Verify asynchronous PostgreSQL connectivity."""

import asyncio

from sqlalchemy import text
from sqlalchemy.exc import OperationalError, InterfaceError

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)


MAX_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 5


async def main():

    print("POSTGRESQL CONNECTIVITY VERIFICATION")

    for attempt in range(1, MAX_ATTEMPTS + 1):

        print(f"\nConnection attempt: {attempt}/{MAX_ATTEMPTS}")

        try:

            async with AsyncSessionLocal() as session:

                result = await session.execute(
                    text("SELECT 1")
                )

                if result.scalar_one() != 1:

                    raise RuntimeError(
                        "Unexpected database response."
                    )

            print("[PASSED] PostgreSQL connection established")
            print("[PASSED] Database query executed")
            print("Final status: PASSED")

            return 0

        except (
            TimeoutError,
            ConnectionError,
            OperationalError,
            InterfaceError,
        ) as error:

            print(
                f"[WARNING] Connection failed: "
                f"{type(error).__name__}"
            )

        finally:

            await close_database_connection()

        if attempt < MAX_ATTEMPTS:

            print(
                f"Retrying in {RETRY_DELAY_SECONDS} seconds..."
            )

            await asyncio.sleep(RETRY_DELAY_SECONDS)

    print("[FAILED] PostgreSQL connection unavailable")
    print("Final status: FAILED")

    return 1


if __name__ == "__main__":

    raise SystemExit(
        asyncio.run(main())
    )