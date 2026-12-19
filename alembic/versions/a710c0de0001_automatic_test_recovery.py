"""Persistent automatic Test Mode recovery."""

from alembic import op

revision = "a710c0de0001"
down_revision = "f0203d7b9f53"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE automatic_test_recoveries (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

            original_payment_id VARCHAR(100) NOT NULL UNIQUE
                REFERENCES payments(razorpay_payment_id)
                ON DELETE RESTRICT,

            razorpay_order_id VARCHAR(100) NOT NULL UNIQUE,

            workspace_id VARCHAR(255) NOT NULL
                CHECK (length(trim(workspace_id)) > 0),

            environment VARCHAR(10) NOT NULL DEFAULT 'TEST'
                CHECK (environment = 'TEST'),

            currency VARCHAR(3) NOT NULL DEFAULT 'INR'
                CHECK (currency = 'INR'),

            predicted_cause VARCHAR(50) NOT NULL,

            confidence DOUBLE PRECISION NOT NULL
                CHECK (confidence BETWEEN 0 AND 1),

            context_key VARCHAR(255) NOT NULL,

            selected_action VARCHAR(50) NOT NULL,

            action_scores JSONB NOT NULL DEFAULT '[]'::jsonb,

            policy_version VARCHAR(50) NOT NULL,

            status VARCHAR(30) NOT NULL DEFAULT 'PENDING'
                CHECK (status IN (
                    'PENDING',
                    'SCHEDULED',
                    'PROCESSING',
                    'AWAITING_CUSTOMER',
                    'VERIFIED',
                    'MANUAL_REVIEW',
                    'STOPPED',
                    'FAILED',
                    'RECONCILIATION_REQUIRED'
                )),

            outstanding_amount_paise BIGINT NOT NULL
                CHECK (outstanding_amount_paise > 0),

            recovered_amount_paise BIGINT NOT NULL DEFAULT 0
                CHECK (
                    recovered_amount_paise >= 0
                    AND recovered_amount_paise <= outstanding_amount_paise
                ),

            attempt_count INTEGER NOT NULL DEFAULT 0
                CHECK (attempt_count BETWEEN 0 AND 1),

            payment_link_id VARCHAR(100) UNIQUE,

            payment_link_url TEXT,

            repayment_payment_id VARCHAR(100) UNIQUE,

            outcome_verified BOOLEAN NOT NULL DEFAULT FALSE,

            attribution_verified BOOLEAN NOT NULL DEFAULT FALSE,

            reward DOUBLE PRECISION
                CHECK (reward BETWEEN 0 AND 1),

            posterior_updated BOOLEAN NOT NULL DEFAULT FALSE,

            scheduled_at TIMESTAMPTZ,

            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

            verified_at TIMESTAMPTZ,

            last_error TEXT,

            verification_evidence JSONB,

            CHECK (
                repayment_payment_id IS NULL OR
                repayment_payment_id <> original_payment_id
            ),

            CHECK (
                status <> 'VERIFIED' OR (
                    outcome_verified
                    AND attribution_verified
                    AND repayment_payment_id IS NOT NULL
                    AND verified_at IS NOT NULL
                    AND recovered_amount_paise =
                        outstanding_amount_paise
                    AND verification_evidence IS NOT NULL
                )
            ),

            CHECK (
                reward IS NULL OR (
                    outcome_verified AND attribution_verified
                )
            ),

            CHECK (
                NOT posterior_updated OR (
                    status = 'VERIFIED'
                    AND reward IS NOT NULL
                    AND outcome_verified
                    AND attribution_verified
                )
            )
        )
    """)

    op.execute("""
        CREATE TABLE automatic_test_posteriors (
            workspace_id VARCHAR(255) NOT NULL,

            environment VARCHAR(10) NOT NULL DEFAULT 'TEST'
                CHECK (environment = 'TEST'),

            context_key VARCHAR(255) NOT NULL,

            action VARCHAR(50) NOT NULL,

            alpha DOUBLE PRECISION NOT NULL DEFAULT 1
                CHECK (alpha > 0 AND alpha < 'Infinity'::float8),

            beta DOUBLE PRECISION NOT NULL DEFAULT 1
                CHECK (beta > 0 AND beta < 'Infinity'::float8),

            update_count INTEGER NOT NULL DEFAULT 0
                CHECK (update_count >= 0),

            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

            PRIMARY KEY (
                workspace_id,
                environment,
                context_key,
                action
            )
        )
    """)

    op.execute("""
        CREATE INDEX ix_auto_test_recovery_schedule
        ON automatic_test_recoveries(status, scheduled_at)
    """)

    op.execute("""
        CREATE INDEX ix_auto_test_recovery_workspace
        ON automatic_test_recoveries(workspace_id, created_at)
    """)

    op.execute("""
        ALTER TABLE automatic_test_recoveries
        ENABLE ROW LEVEL SECURITY
    """)

    op.execute("""
        ALTER TABLE automatic_test_posteriors
        ENABLE ROW LEVEL SECURITY
    """)


def downgrade():
    op.drop_table("automatic_test_posteriors")
    op.drop_table("automatic_test_recoveries")
