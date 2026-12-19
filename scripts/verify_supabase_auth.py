"""Verifies Supabase database authentication directly."""

import asyncio
import ssl
from getpass import getpass
from pathlib import Path

import asyncpg
import certifi


async def verify_authentication():

    password = getpass("Enter Supabase database password: ")

    certificate_path = (
        Path(__file__).resolve().parents[1]
        / "certificates"
        / "supabase-ca.crt"
    )

    ssl_context = ssl.create_default_context(
        cafile=certifi.where()
    )

    ssl_context.load_verify_locations(
        cafile=str(certificate_path)
    )

    connection = None

    try:
        connection = await asyncpg.connect(
            user="postgres.eaoyzfjsdrpcqozrawnc",
            password=password,
            host="aws-0-ap-northeast-1.pooler.supabase.com",
            port=5432,
            database="postgres",
            ssl=ssl_context,
            timeout=15,
        )

        result = await connection.fetchval("SELECT 1")

        print("\nSupabase authentication: PASSED")
        print("Database query result:", result)

    except Exception as exc:
        print("\nSupabase authentication: FAILED")
        print("Error type:", type(exc).__name__)
        print("Error message:", str(exc))
        print("SQLSTATE:", getattr(exc, "sqlstate", None))
        raise SystemExit(1) from None

    finally:
        if connection is not None:
            await connection.close()

        print("Database connection released.")


if __name__ == "__main__":
    asyncio.run(verify_authentication())