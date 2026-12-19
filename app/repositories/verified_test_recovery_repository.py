import json

from sqlalchemy import text


class VerifiedTestRecoveryRepository:

    def __init__(self, session):
        self.session = session

    async def get(self, payment_id, uid):
        result = await self.session.execute(
            text("""
                SELECT *
                FROM verified_test_recoveries
                WHERE original_payment_id = :payment_id
                AND authorized_by = :uid
            """),
            {
                "payment_id": payment_id,
                "uid": uid,
            },
        )

        row = result.mappings().first()

        return dict(row) if row else None

    async def authorize(
        self, payment_id, order_id, amount, uid
    ):
        await self.session.execute(
            text("""
                INSERT INTO verified_test_recoveries (
                    original_payment_id,
                    razorpay_order_id,
                    outstanding_amount_paise,
                    authorized_by
                )
                VALUES (
                    :payment_id,
                    :order_id,
                    :amount,
                    :uid
                )
                ON CONFLICT DO NOTHING
            """),
            {
                "payment_id": payment_id,
                "order_id": order_id,
                "amount": amount,
                "uid": uid,
            },
        )

        row = await self.get(payment_id, uid)

        if not row:
            raise ValueError(
                "Order already assigned to another recovery"
            )

        return row

    async def mark_verified(
        self, payment_id, uid, repayment_id, evidence
    ):
        await self.session.execute(
            text("""
                UPDATE verified_test_recoveries
                SET status = 'VERIFIED',
                    repayment_payment_id = :repayment_id,
                    recovered_amount_paise =
                        outstanding_amount_paise,
                    outcome_verified = TRUE,
                    attribution_verified = TRUE,
                    verified_at = NOW(),
                    verification_evidence =
                        CAST(:evidence AS JSONB)
                WHERE original_payment_id = :payment_id
                AND authorized_by = :uid
                AND environment = 'TEST'
                AND status = 'AUTHORIZED'
            """),
            {
                "payment_id": payment_id,
                "uid": uid,
                "repayment_id": repayment_id,
                "evidence": json.dumps(evidence),
            },
        )

        return await self.get(payment_id, uid)

    async def summary(self, uid):
        result = await self.session.execute(
            text("""
                SELECT
                    COUNT(*) FILTER (
                        WHERE status = 'VERIFIED'
                    ) AS verified_count,

                    COUNT(*) FILTER (
                        WHERE status = 'AUTHORIZED'
                    ) AS pending_count,

                    COALESCE(SUM(
                        recovered_amount_paise
                    ) FILTER (
                        WHERE status = 'VERIFIED'
                        AND outcome_verified
                        AND attribution_verified
                    ), 0) AS recovered_amount_paise

                FROM verified_test_recoveries
                WHERE authorized_by = :uid
                AND environment = 'TEST'
            """),
            {"uid": uid},
        )

        return dict(result.mappings().one())
