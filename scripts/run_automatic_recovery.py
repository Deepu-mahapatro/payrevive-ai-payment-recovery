"""Restricted automatic Test Mode recovery processor."""

import asyncio
import logging
import os

from sqlalchemy import text
from dotenv import load_dotenv

load_dotenv()

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.workspace.store import database

from app.recovery.automatic.config import (
    require_automatic_test_mode,
)

from app.recovery.automatic.orchestrator import (
    prepare_recovery,
)

from app.recovery.automatic.execution import (
    execute_checkout,
)

from app.services.verified_test_recovery_service import (
    require_test_mode,
)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)

logger = logging.getLogger("automatic_recovery")


async def candidates():
    from app.features.payrevive_test_history import scope, owned_orders
    sc = scope()
    if not sc:
        raise RuntimeError("Link matching Test credentials in Settings")
    orders = sorted(owned_orders(sc))
    if not orders:
        return []

    async with AsyncSessionLocal() as session:

        result = await session.execute(
            text("""
                SELECT
                    p.razorpay_payment_id AS payment_id,
                    o.razorpay_order_id AS order_id
                FROM payments p
                JOIN orders o ON o.id = p.order_id
                JOIN predictions pr ON pr.payment_id = p.id
                WHERE p.status = 'failed' AND o.razorpay_order_id=ANY(CAST(:orders AS text[]))
                  AND p.currency = 'INR'
                  AND pr.model_version = '2.0.0'
                  AND o.status IN ('created', 'attempted')
                  AND o.amount_due > 0
                  AND pr.created_at >= NOW() - INTERVAL '15 minutes'
                  AND NOT EXISTS (
                      SELECT 1
                      FROM automatic_test_recoveries a
                      WHERE a.original_payment_id =
                            p.razorpay_payment_id
                         OR a.razorpay_order_id =
                            o.razorpay_order_id
                  )
                  AND NOT EXISTS (
                      SELECT 1
                      FROM verified_test_recoveries v
                      WHERE v.original_payment_id =
                            p.razorpay_payment_id
                         OR v.razorpay_order_id =
                            o.razorpay_order_id
                  )
                ORDER BY pr.created_at DESC
                LIMIT 20
            """), {"orders": orders}
        )

        return [dict(row) for row in result.mappings()]


async def process_once():

    require_automatic_test_mode()
    require_test_mode()

    # Explicit allowlist: only the configured Test workspace.
    allowed_uid = os.environ.get(
        "AUTOMATIC_TEST_WORKSPACE_ID", ""
    ).strip()

    if not allowed_uid:
        raise RuntimeError(
            "AUTOMATIC_TEST_WORKSPACE_ID is required"
        )

    for candidate in await candidates():

        payment_id = candidate["payment_id"]
        order_id = candidate["order_id"]

        with database() as db:
            owned = db.execute(
                """
                SELECT uid FROM checkout
                WHERE order_id = ? AND uid = ?
                """,
                (order_id, allowed_uid),
            ).fetchone()

        if not owned:
            continue

        try:

            record = await prepare_recovery(
                payment_id=payment_id,
                workspace_id=allowed_uid,
                authorized_order_id=order_id,
            )

            logger.info(
                "Decision payment=%s status=%s action=%s",
                payment_id,
                record.get("status"),
                record.get("selected_action"),
            )

        except Exception as error:

            logger.error(
                "Preparation failed payment=%s error=%s",
                payment_id,
                type(error).__name__,
            )

    async with AsyncSessionLocal() as session:

        result = await session.execute(
            text("""
                SELECT id, workspace_id
                FROM automatic_test_recoveries
                WHERE environment = 'TEST'
                  AND workspace_id = :uid
                  AND attempt_count = 0
                  AND selected_action IN (
                      'REQUEST_REAUTHENTICATION',
                      'REQUEST_ALTERNATIVE_METHOD'
                  )
                  AND (
                      status = 'PENDING'
                      OR (
                          status = 'SCHEDULED'
                          AND scheduled_at <= NOW()
                      )
                  )
            """),
            {"uid": allowed_uid},
        )

        pending = [dict(row) for row in result.mappings()]

    for record in pending:

        try:

            result = await execute_checkout(
                record["id"],
                record["workspace_id"],
            )

            logger.info(
                "Execution recovery=%s status=%s",
                record["id"],
                result.get("status"),
            )

        except Exception as error:

            logger.error(
                "Execution failed recovery=%s error=%s",
                record["id"],
                type(error).__name__,
            )


async def reconcile_paid():
    """Only poll locally settled cases. Recheck receipt also works before local sync."""
    from app.recovery.automatic.checkout_flow import reconcile
    uid = os.environ["AUTOMATIC_TEST_WORKSPACE_ID"].strip()
    # A browser refresh may see the capture before the webhook reaches Postgres.
    # The cache is only a scheduling hint. Reconciliation fetches fresh evidence.
    with database() as cache:
        paid = [r[0] for r in cache.execute("""
            SELECT DISTINCT json_extract(h.payload,'$.order_id')
            FROM gateway_history h JOIN connections c ON c.binding=h.binding
            WHERE c.uid=? AND c.mode='test' AND json_extract(h.payload,'$.order_status')='paid'
        """, (uid,)) if r[0]]
    async with AsyncSessionLocal() as session:
        ids = (await session.scalars(text("""
            SELECT a.original_payment_id FROM automatic_test_recoveries a
            JOIN orders o ON o.razorpay_order_id=a.razorpay_order_id
            WHERE a.workspace_id=:uid AND a.environment='TEST'
              AND a.status='AWAITING_CUSTOMER' AND ((o.status='paid' AND o.amount_due=0) OR a.razorpay_order_id=ANY(CAST(:paid AS text[])))
            ORDER BY a.created_at DESC LIMIT 20
        """), {"uid": uid, "paid": paid})).all()
    for pid in ids:
        try:
            await reconcile(uid, pid)
        except Exception as exc:
            logger.warning("Receipt pending %s (%s)", pid, type(exc).__name__)


async def main():

    require_automatic_test_mode()

    logger.info("Automatic Test recovery processor started")

    try:

        while True:

            await process_once()
            await asyncio.sleep(15)

    finally:

        await close_database_connection()


if __name__ == "__main__":
    asyncio.run(main())
