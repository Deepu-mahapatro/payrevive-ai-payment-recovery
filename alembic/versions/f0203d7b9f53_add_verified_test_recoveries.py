"""add verified test recoveries

Revision ID: f0203d7b9f53
Revises: 2578badfbf1a
Create Date: 2026-12-13 18:15:15.206650

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f0203d7b9f53'
down_revision: Union[str, Sequence[str], None] = '2578badfbf1a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None



def upgrade():
    op.execute("""
        CREATE TABLE verified_test_recoveries (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

            original_payment_id VARCHAR(100) NOT NULL UNIQUE
                REFERENCES payments(razorpay_payment_id)
                ON DELETE RESTRICT,

            razorpay_order_id VARCHAR(100) NOT NULL UNIQUE,

            repayment_payment_id VARCHAR(100) UNIQUE,

            authorized_by VARCHAR(255) NOT NULL
                CHECK (length(trim(authorized_by)) > 0),

            environment VARCHAR(10) NOT NULL DEFAULT 'TEST'
                CHECK (environment = 'TEST'),

            currency VARCHAR(3) NOT NULL DEFAULT 'INR'
                CHECK (currency = 'INR'),

            outstanding_amount_paise BIGINT NOT NULL
                CHECK (outstanding_amount_paise > 0),

            recovered_amount_paise BIGINT NOT NULL DEFAULT 0
                CHECK (recovered_amount_paise >= 0),

            status VARCHAR(30) NOT NULL DEFAULT 'AUTHORIZED'
                CHECK (
                    status IN (
                        'AUTHORIZED',
                        'VERIFIED',
                        'CANCELLED'
                    )
                ),

            outcome_verified BOOLEAN NOT NULL DEFAULT FALSE,

            attribution_verified BOOLEAN NOT NULL DEFAULT FALSE,

            authorized_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

            verified_at TIMESTAMPTZ,

            verification_evidence JSONB,

            CONSTRAINT ck_verified_test_distinct_payment
                CHECK (
                    repayment_payment_id IS NULL OR
                    repayment_payment_id <> original_payment_id
                ),

            CONSTRAINT ck_verified_test_consistency
                CHECK (
                    (
                        status = 'VERIFIED'
                        AND outcome_verified
                        AND attribution_verified
                        AND repayment_payment_id IS NOT NULL
                        AND recovered_amount_paise =
                            outstanding_amount_paise
                        AND verified_at IS NOT NULL
                        AND verified_at >= authorized_at
                        AND verification_evidence IS NOT NULL
                        AND jsonb_typeof(verification_evidence) = 'object'
                    )
                    OR
                    (
                        status IN ('AUTHORIZED', 'CANCELLED')
                        AND NOT outcome_verified
                        AND NOT attribution_verified
                        AND recovered_amount_paise = 0
                        AND verified_at IS NULL
                        AND repayment_payment_id IS NULL
                        AND verification_evidence IS NULL
                    )
                )
        )
    """)

    op.execute("""
        ALTER TABLE verified_test_recoveries
        ENABLE ROW LEVEL SECURITY
    """)


def downgrade():
    op.drop_table("verified_test_recoveries")
