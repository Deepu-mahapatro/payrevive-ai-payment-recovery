"""Workspace-scoped verified Test Mode recovery queries."""

from sqlalchemy import text

from app.db.session import AsyncSessionLocal


# The legacy view starts at manual cases, so standalone automatic receipts
# need their own branch. Prefer a verified manual claim on a shared order.
RECEIPTS = """
WITH manual AS (
    SELECT original_payment_id, razorpay_order_id, authorized_by AS workspace_id,
           environment, status, outstanding_amount_paise AS original_amount_paise,
           recovered_amount_paise, outstanding_amount_paise-recovered_amount_paise AS remaining_amount_paise,
           outcome_verified, attribution_verified, repayment_payment_id, verified_at,
           'MANUAL'::text AS recovery_source, NULL::text AS automatic_action,
           NULL::text AS automatic_status, FALSE AS posterior_updated, NULL::float8 AS reward
    FROM verified_test_recoveries
    WHERE authorized_by=:workspace AND environment='TEST'
), receipts AS (
    SELECT * FROM manual
    UNION ALL
    SELECT original_payment_id, razorpay_order_id, workspace_id, environment,
           status, outstanding_amount_paise, recovered_amount_paise,
           outstanding_amount_paise-recovered_amount_paise,
           outcome_verified, attribution_verified, repayment_payment_id, verified_at,
           'AUTOMATIC', selected_action, status, posterior_updated, reward
    FROM automatic_test_recoveries a
    WHERE workspace_id=:workspace AND environment='TEST'
      AND status='VERIFIED' AND outcome_verified AND attribution_verified
      AND verified_at IS NOT NULL AND verification_evidence IS NOT NULL
      AND repayment_payment_id IS NOT NULL
      AND recovered_amount_paise=outstanding_amount_paise
      AND NOT EXISTS (SELECT 1 FROM manual m WHERE m.status='VERIFIED' AND
           (m.razorpay_order_id=a.razorpay_order_id OR m.repayment_payment_id=a.repayment_payment_id))
)
"""


async def get_recovery_summary(workspace_id):

    async with AsyncSessionLocal() as session:

        result = await session.execute(
            text(RECEIPTS + """
                SELECT
                    COUNT(*) FILTER (
                        WHERE status = 'VERIFIED'
                          AND outcome_verified
                          AND attribution_verified
                    ) AS verified_count,

                    COALESCE(
                        SUM(recovered_amount_paise) FILTER (
                            WHERE status = 'VERIFIED'
                              AND outcome_verified
                              AND attribution_verified
                        ),
                        0
                    ) AS recovered_amount_paise

                FROM receipts
                WHERE workspace_id = :workspace
                  AND environment = 'TEST'
            """),
            {"workspace": workspace_id},
        )

        row = result.mappings().one()

        return {
            "environment": "TEST",
            "verified_count": int(row["verified_count"]),
            "recovered_amount_paise": int(
                row["recovered_amount_paise"]
            ),
            "real_revenue_paise": 0,
        }


async def get_recovery_case(payment_id, workspace_id):

    async with AsyncSessionLocal() as session:

        result = await session.execute(
            text(RECEIPTS + """
                SELECT *
                FROM receipts
                WHERE original_payment_id = :payment
                  AND workspace_id = :workspace
                  AND environment = 'TEST'
                ORDER BY (status='VERIFIED') DESC
            """),
            {
                "payment": payment_id,
                "workspace": workspace_id,
            },
        )

        row = result.mappings().first()

        return dict(row) if row else None
