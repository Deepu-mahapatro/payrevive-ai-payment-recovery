"""Aggregate recovery decisions and execution safety."""

from collections import Counter

from app.db.session import AsyncSessionLocal

from app.schemas.analytics import AnalyticsRequest

from app.schemas.recovery_analytics import (
    RecoveryAnalyticsResponse,
    RecoverySafetySummary,
)

from app.repositories.recovery_analytics_repository import (
    RecoveryAnalyticsRepository,
)

from app.services.analytics_aggregation_service import (
    analytics_aggregation_service,
)

from app.services.analytics_calculation_service import (
    analytics_calculation_service,
)


class RecoveryAnalyticsService:

    def __init__(self):

        self.aggregation = analytics_aggregation_service

        self.calculator = analytics_calculation_service

    @staticmethod
    def validate_unique_records(rows):

        identifiers = [
            row["id"]
            for row in rows
        ]

        if len(identifiers) != len(set(identifiers)):

            raise ValueError(
                "Duplicate recovery records."
            )

    @staticmethod
    def validate_flags(row, false_fields):

        if row["simulation_only"] is not True:

            raise ValueError(
                "Non-simulation record detected."
            )

        if row["deployment_status"] != "NOT_APPROVED":

            raise ValueError(
                "Unexpected deployment status."
            )

        for field in false_fields:

            if row[field] is not False:

                raise ValueError(
                    f"Unsafe recovery flag: {field}"
                )

        if type(row["manual_review_required"]) is not bool:

            raise ValueError(
                "Invalid manual review flag."
            )

    def validate_decisions(self, rows):

        self.validate_unique_records(rows)

        for row in rows:

            if row["decision_source"] != "DATABASE":

                raise ValueError(
                    "Invalid stored decision source."
                )

            self.validate_flags(

                row,

                (
                    "execution_authorized",

                    "automatic_payment_retry_allowed",

                    "learning_allowed",

                    "feedback_expected",
                ),
            )

    def validate_executions(self, rows):

        self.validate_unique_records(rows)

        decision_ids = [
            row["decision_id"]
            for row in rows
        ]

        if len(decision_ids) != len(set(decision_ids)):

            raise ValueError(
                "Duplicate execution for recovery decision."
            )

        for row in rows:

            if row["execution_source"] != "DATABASE":

                raise ValueError(
                    "Invalid stored execution source."
                )

            if row["execution_status"] not in (
                "BLOCKED",
                "STOPPED",
            ):

                raise ValueError(
                    "Unsupported execution status."
                )

            if row["execution_mode"] != "SIMULATION_ONLY":

                raise ValueError(
                    "Invalid execution mode."
                )

            if row["effective_action"] not in (
                "MANUAL_REVIEW",
                "STOP_RETRY",
            ):

                raise ValueError(
                    "Unsafe effective action."
                )

            self.validate_flags(

                row,

                (
                    "execution_authorized",

                    "execution_performed",

                    "gateway_called",

                    "customer_contacted",

                    "payment_link_created",

                    "automatic_payment_retry_allowed",

                    "learning_allowed",

                    "feedback_expected",
                ),
            )

    @staticmethod
    def normalize_category(value):

        if not isinstance(value, str):

            raise ValueError(
                "Invalid recovery category."
            )

        value = value.strip()

        if not value:

            raise ValueError(
                "Empty recovery category."
            )

        return value

    def distribution(self, rows, field):

        counts = Counter(

            self.normalize_category(row[field])

            for row in rows
        )

        return self.aggregation.aggregate_distribution(

            counts=dict(counts)
        )

    def aggregate_blocking_reasons(self, executions):

        counts = Counter()

        for row in executions:

            reasons = row["block_reasons"]

            if not isinstance(reasons, list) or not reasons:

                raise ValueError(
                    "Missing execution blocking reasons."
                )

            normalized = {

                self.normalize_category(reason)

                for reason in reasons
            }

            counts.update(normalized)

        return self.aggregation.aggregate_distribution(

            counts=dict(counts)
        )

    def build_response(
        self,
        *,
        request: AnalyticsRequest,
        data: dict,
        source: str,
    ) -> RecoveryAnalyticsResponse:

        decisions = data["decisions"]

        executions = data["executions"]

        self.validate_decisions(decisions)

        self.validate_executions(executions)

        decision_latencies = [

            row["latency_ms"]

            for row in decisions

            if row["latency_ms"] is not None
        ]

        execution_latencies = [

            row["latency_ms"]

            for row in executions

            if row["latency_ms"] is not None
        ]

        blocked = sum(

            row["execution_status"] == "BLOCKED"

            for row in executions
        )

        stopped = sum(

            row["execution_status"] == "STOPPED"

            for row in executions
        )

        decision_summary = (
            self.aggregation.aggregate_decisions(

                total_recovery_decisions=len(decisions),

                latency_values_ms=decision_latencies,
            )
        )

        execution_summary = (
            self.aggregation.aggregate_executions(

                blocked_executions=blocked,

                stopped_executions=stopped,
            )
        )

        safety = RecoverySafetySummary(

            simulation_only_decisions=sum(

                row["simulation_only"] is True

                for row in decisions
            ),

            simulation_only_executions=sum(

                row["simulation_only"] is True

                for row in executions
            ),
        )

        response = RecoveryAnalyticsResponse(

            metadata=self.aggregation.build_metadata(

                date_range=request.date_range,

                source=source,

                currency=request.currency,
            ),

            decisions=decision_summary,

            executions=execution_summary,

            safety=safety,

            decision_status_distribution=(
                self.distribution(
                    decisions,
                    "decision_status",
                )
            ),

            decision_action_distribution=(
                self.distribution(
                    decisions,
                    "selected_action",
                )
            ),

            selection_method_distribution=(
                self.distribution(
                    decisions,
                    "selection_method",
                )
            ),

            decision_eligibility_distribution=(
                self.distribution(
                    decisions,
                    "eligibility_status",
                )
            ),

            execution_status_distribution=(
                self.distribution(
                    executions,
                    "execution_status",
                )
            ),

            execution_selected_action_distribution=(
                self.distribution(
                    executions,
                    "selected_action",
                )
            ),

            execution_effective_action_distribution=(
                self.distribution(
                    executions,
                    "effective_action",
                )
            ),

            execution_operation_distribution=(
                self.distribution(
                    executions,
                    "operation",
                )
            ),

            blocking_reason_distribution=(
                self.aggregate_blocking_reasons(
                    executions
                )
            ),

            manual_review_decisions=sum(

                row["manual_review_required"] is True

                for row in decisions
            ),

            manual_review_executions=sum(

                row["manual_review_required"] is True

                for row in executions
            ),

            changed_execution_actions=sum(

                row["selected_action"]
                != row["effective_action"]

                for row in executions
            ),

            execution_latency_sample_count=len(
                execution_latencies
            ),

            average_execution_latency_ms=(
                self.calculator.average(

                    execution_latencies,

                    precision=2,
                )
            ),
        )

        return RecoveryAnalyticsResponse.model_validate_json(

            response.model_dump_json()
        )

    async def get_analytics(
        self,
        *,
        request: AnalyticsRequest,
    ) -> RecoveryAnalyticsResponse:

        request = AnalyticsRequest.model_validate_json(

            request.model_dump_json()
        )

        async with AsyncSessionLocal() as session:

            repository = RecoveryAnalyticsRepository(
                session
            )

            data = await repository.collect(
                request
            )

        return self.build_response(

            request=request,

            data=data,

            source="DATABASE",
        )


recovery_analytics_service = RecoveryAnalyticsService()