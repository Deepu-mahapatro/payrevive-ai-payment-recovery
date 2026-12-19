"""Persistent automatic Test Mode recovery decisions."""

import json

from sqlalchemy import text


class AutomaticRecoveryRepository:

    def __init__(self, session):
        self.session = session

    async def get(self, payment_id, workspace_id):

        result = await self.session.execute(
            text("""
                SELECT *
                FROM automatic_test_recoveries
                WHERE original_payment_id = :payment_id
                  AND workspace_id = :workspace_id
                  AND environment = 'TEST'
            """),
            {
                "payment_id": payment_id,
                "workspace_id": workspace_id,
            },
        )

        row = result.mappings().first()
        return dict(row) if row else None

    async def create(
        self,
        *,
        payment_id,
        order_id,
        workspace_id,
        context,
        decision,
    ):

        if context.environment != "TEST":
            raise ValueError("Test Mode required")

        if not context.workspace_authorized:
            raise ValueError("Workspace authorization required")

        if context.outstanding_amount_paise <= 0:
            raise ValueError("No outstanding payment")

        action = decision["selected_action"]

        if action == "MANUAL_REVIEW":
            status = "MANUAL_REVIEW"
        elif action == "STOP_RETRY":
            status = "STOPPED"
        elif action == "SCHEDULE_PAYMENT_LINK":
            status = "SCHEDULED"
        else:
            status = "PENDING"

        await self.session.execute(
            text("""
                INSERT INTO automatic_test_recoveries (
                    original_payment_id,
                    razorpay_order_id,
                    workspace_id,
                    predicted_cause,
                    confidence,
                    context_key,
                    selected_action,
                    action_scores,
                    policy_version,
                    status,
                    outstanding_amount_paise,
                    scheduled_at
                )
                VALUES (
                    :payment_id,
                    :order_id,
                    :workspace_id,
                    :predicted_cause,
                    :confidence,
                    :context_key,
                    :action,
                    CAST(:action_scores AS JSONB),
                    :policy_version,
                    :status,
                    :amount,
                    CASE
                        WHEN CAST(:is_scheduled AS BOOLEAN)
                        THEN NOW() + INTERVAL '5 minutes'
                        ELSE NULL
                    END
                )
                ON CONFLICT DO NOTHING
            """),
            {
                "payment_id": payment_id,
                "order_id": order_id,
                "workspace_id": workspace_id,
                "predicted_cause": context.predicted_cause,
                "confidence": context.confidence,
                "context_key": decision["context_key"],
                "action": action,
                "action_scores": json.dumps(
                    decision["action_scores"]
                ),
                "policy_version": decision["policy_version"],
                "status": status,
                "is_scheduled": status == "SCHEDULED",
                "amount": context.outstanding_amount_paise,
            },
        )

        record = await self.get(
            payment_id,
            workspace_id,
        )

        if record is None:
            raise ValueError(
                "Recovery already exists or ownership conflict"
            )

        return record

    async def claim(self, recovery_id, workspace_id):

        result = await self.session.execute(
            text("""
                UPDATE automatic_test_recoveries
                SET status = 'PROCESSING',
                    attempt_count = attempt_count + 1,
                    updated_at = NOW()
                WHERE id = CAST(:recovery_id AS UUID)
                  AND workspace_id = :workspace_id
                  AND environment = 'TEST'
                  AND attempt_count = 0
                  AND (
                    status = 'PENDING'
                    OR (
                        status = 'SCHEDULED'
                        AND scheduled_at <= NOW()
                    )
                  )
                RETURNING *
            """),
            {
                "recovery_id": str(recovery_id),
                "workspace_id": workspace_id,
            },
        )

        row = result.mappings().first()
        return dict(row) if row else None
