"""Inspect PostgreSQL analytics query performance."""

import json

from sqlalchemy import text

from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.analytics import AnalyticsRequest


ANALYTICS_TABLES = (
    "payments",
    "orders",
    "predictions",
    "recovery_decisions",
    "recovery_executions",
    "recovery_outcomes",
    "recovery_feedback",
)


class AnalyticsPerformanceRepository:

    def __init__(self, session: AsyncSession):

        self.session = session

    async def get_indexes(self) -> list[dict]:

        statement = text("""
            SELECT
                schemaname,
                tablename,
                indexname,
                indexdef
            FROM pg_indexes
            WHERE schemaname = 'public'
              AND tablename IN (
                  'payments',
                  'orders',
                  'predictions',
                  'recovery_decisions',
                  'recovery_executions',
                  'recovery_outcomes',
                  'recovery_feedback'
              )
            ORDER BY tablename, indexname
        """)

        result = await self.session.execute(
            statement
        )

        return [
            dict(row)
            for row in result.mappings()
        ]

    async def get_table_statistics(self) -> list[dict]:

        statement = text("""
            SELECT
                relname AS table_name,
                n_live_tup AS estimated_rows,
                seq_scan,
                idx_scan,
                last_analyze,
                last_autoanalyze
            FROM pg_stat_user_tables
            WHERE schemaname = 'public'
              AND relname IN (
                  'payments',
                  'orders',
                  'predictions',
                  'recovery_decisions',
                  'recovery_executions',
                  'recovery_outcomes',
                  'recovery_feedback'
              )
            ORDER BY relname
        """)

        result = await self.session.execute(
            statement
        )

        return [
            dict(row)
            for row in result.mappings()
        ]

    async def explain_payment_query(
        self,
        request: AnalyticsRequest,
    ) -> dict:

        statement = text("""
            EXPLAIN (
                ANALYZE,
                BUFFERS,
                FORMAT JSON
            )
            SELECT
                COUNT(id) AS total_payments,

                COUNT(id) FILTER (
                    WHERE status = 'captured'
                    AND captured IS TRUE
                ) AS successful_payments,

                COUNT(id) FILTER (
                    WHERE status = 'failed'
                ) AS failed_payments,

                COALESCE(
                    SUM(amount) FILTER (
                        WHERE status = 'captured'
                        AND captured IS TRUE
                    ),
                    0
                ) AS successful_payment_value_paise

            FROM public.payments

            WHERE currency = :currency

              AND razorpay_created_at >= :start_date

              AND razorpay_created_at < :end_date
        """)

        result = await self.session.execute(
            statement,
            {
                "currency": request.currency,
                "start_date": request.date_range.start,
                "end_date": request.date_range.end,
            },
        )

        plan = result.scalar_one()

        if isinstance(plan, str):

            plan = json.loads(plan)

        return plan[0]

    @staticmethod
    def extract_nodes(plan: dict) -> list[dict]:

        nodes = []

        def visit(node):

            nodes.append({
                "node_type": node.get("Node Type"),
                "relation": node.get("Relation Name"),
                "index": node.get("Index Name"),
                "actual_rows": node.get("Actual Rows"),
                "actual_total_time_ms": node.get(
                    "Actual Total Time"
                ),
                "shared_hit_blocks": node.get(
                    "Shared Hit Blocks",
                    0,
                ),
                "shared_read_blocks": node.get(
                    "Shared Read Blocks",
                    0,
                ),
            })

            for child in node.get("Plans", []):

                visit(child)

        visit(plan["Plan"])

        return nodes

    async def inspect(
        self,
        request: AnalyticsRequest,
    ) -> dict:

        if self.session.in_transaction():

            raise RuntimeError(
                "Performance inspection requires a fresh session."
            )

        async with self.session.begin():

            await self.session.execute(
                text(
                    "SET TRANSACTION "
                    "ISOLATION LEVEL REPEATABLE READ, READ ONLY"
                )
            )

            await self.session.execute(
                text(
                    "SET LOCAL statement_timeout = '30s'"
                )
            )

            indexes = await self.get_indexes()

            statistics = await self.get_table_statistics()

            plan = await self.explain_payment_query(
                request
            )

        return {
            "indexes": indexes,
            "table_statistics": statistics,
            "planning_time_ms": plan.get(
                "Planning Time"
            ),
            "execution_time_ms": plan.get(
                "Execution Time"
            ),
            "execution_nodes": self.extract_nodes(
                plan
            ),
            "execution_plan": plan,
        }