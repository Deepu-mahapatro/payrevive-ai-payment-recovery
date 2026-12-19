"""Persistent, isolated Test Mode posterior state."""

from sqlalchemy import text

from app.recovery.automatic.bandit import Posterior


class AutomaticPosteriorRepository:

    def __init__(self, session):
        self.session = session

    async def load(self, workspace_id, context_key):

        result = await self.session.execute(
            text("""
                SELECT action, alpha, beta
                FROM automatic_test_posteriors
                WHERE workspace_id = :workspace_id
                  AND environment = 'TEST'
                  AND context_key = :context_key
            """),
            {
                "workspace_id": workspace_id,
                "context_key": context_key,
            },
        )

        return {
            row.action: Posterior(
                alpha=float(row.alpha),
                beta=float(row.beta),
            )
            for row in result
        }

    async def apply_verified_reward(
        self, recovery_id, workspace_id
    ):
        result = await self.session.execute(
            text("""
                WITH claimed AS (
                    UPDATE automatic_test_recoveries
                    SET posterior_updated = TRUE,
                        updated_at = NOW()
                    WHERE id = CAST(:recovery_id AS UUID)
                      AND workspace_id = :workspace_id
                      AND environment = 'TEST'
                      AND status = 'VERIFIED'
                      AND outcome_verified = TRUE
                      AND attribution_verified = TRUE
                      AND reward IS NOT NULL
                      AND posterior_updated = FALSE
                    RETURNING
                        workspace_id,
                        context_key,
                        selected_action,
                        reward
                )
                INSERT INTO automatic_test_posteriors (
                    workspace_id,
                    environment,
                    context_key,
                    action,
                    alpha,
                    beta,
                    update_count
                )
                SELECT
                    workspace_id,
                    'TEST',
                    context_key,
                    selected_action,
                    1 + reward,
                    2 - reward,
                    1
                FROM claimed
                ON CONFLICT (
                    workspace_id,
                    environment,
                    context_key,
                    action
                )
                DO UPDATE SET
                    alpha =
                        automatic_test_posteriors.alpha
                        + EXCLUDED.alpha - 1,
                    beta =
                        automatic_test_posteriors.beta
                        + EXCLUDED.beta - 1,
                    update_count =
                        automatic_test_posteriors.update_count + 1,
                    updated_at = NOW()
                RETURNING action, alpha, beta, update_count
            """),
            {
                "recovery_id": str(recovery_id),
                "workspace_id": workspace_id,
            },
        )

        row = result.mappings().first()
        return dict(row) if row else None
