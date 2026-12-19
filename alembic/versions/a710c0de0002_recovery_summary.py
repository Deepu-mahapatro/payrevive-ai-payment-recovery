"""Unified Test Mode recovery summary."""

from alembic import op

revision = "a710c0de0002"
down_revision = "a710c0de0001"
branch_labels = None
depends_on = None


def upgrade():

    op.execute("""
        CREATE VIEW unified_test_recovery_summary
        WITH (security_invoker = true)
        AS
        SELECT
            v.original_payment_id,
            v.razorpay_order_id,
            v.authorized_by AS workspace_id,
            v.environment,
            v.status,
            v.outstanding_amount_paise
                AS original_amount_paise,
            v.recovered_amount_paise,
            CASE
                WHEN v.status = 'VERIFIED'
                THEN 0
                ELSE v.outstanding_amount_paise
            END AS remaining_amount_paise,
            v.outcome_verified,
            v.attribution_verified,
            v.repayment_payment_id,
            v.verified_at,
            CASE
                WHEN a.id IS NOT NULL
                THEN 'AUTOMATIC_CHECKOUT_ASSOCIATED'
                ELSE 'MANUAL'
            END AS recovery_source,
            a.selected_action AS automatic_action,
            a.status AS automatic_status,
            COALESCE(a.posterior_updated, FALSE)
                AS posterior_updated
        FROM verified_test_recoveries v
        LEFT JOIN automatic_test_recoveries a
          ON a.original_payment_id = v.original_payment_id
         AND a.razorpay_order_id = v.razorpay_order_id
         AND a.workspace_id = v.authorized_by
         AND a.environment = v.environment
    """)


def downgrade():
    op.execute(
        "DROP VIEW unified_test_recovery_summary"
    )
