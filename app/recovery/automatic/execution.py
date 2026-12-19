"""Prepare authorized automatic Test Mode checkout."""

from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from app.db.session import AsyncSessionLocal
from razorpay_integration.client import client

from app.recovery.automatic.config import (
    require_automatic_test_mode,
)

from app.recovery.automatic.repository import (
    AutomaticRecoveryRepository,
)

from app.services.verified_test_recovery_service import (
    require_test_mode,
    authorize_recovery,
)


SUPPORTED_ACTIONS = {
    "REQUEST_REAUTHENTICATION",
    "REQUEST_ALTERNATIVE_METHOD",
}


async def execute_checkout(recovery_id, workspace_id):

    require_automatic_test_mode()
    require_test_mode()

    async with AsyncSessionLocal() as session:

        repo = AutomaticRecoveryRepository(session)

        record = await repo.claim(
            recovery_id,
            workspace_id,
        )

        await session.commit()

    if record is None:
        return {"status": "SKIPPED"}

    payment_id = record["original_payment_id"]

    try:

        if record["selected_action"] not in SUPPORTED_ACTIONS:
            raise ValueError("Action handler not implemented")

        from app.recovery.automatic.checkout_flow import options
        checkout = await options(record,workspace_id)

        async with AsyncSessionLocal() as session:

            await session.execute(
                text("""
                    UPDATE automatic_test_recoveries
                    SET status = 'AWAITING_CUSTOMER',
                        updated_at = NOW()
                    WHERE id = CAST(:id AS UUID)
                      AND workspace_id = :workspace
                      AND status = 'PROCESSING'
                """),
                {
                    "id": str(recovery_id),
                    "workspace": workspace_id,
                },
            )

            await session.commit()

        return {
            "status": "AWAITING_CUSTOMER",
            "checkout": checkout,
        }

    except Exception as error:

        async with AsyncSessionLocal() as session:

            await session.execute(
                text("""
                    UPDATE automatic_test_recoveries
                    SET status = 'RECONCILIATION_REQUIRED',
                        last_error = :error,
                        updated_at = NOW()
                    WHERE id = CAST(:id AS UUID)
                      AND workspace_id = :workspace
                      AND status = 'PROCESSING'
                """),
                {
                    "id": str(recovery_id),
                    "workspace": workspace_id,
                    "error": type(error).__name__,
                },
            )

            await session.commit()

        raise
