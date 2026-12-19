"""Build unified dashboard responses from cached analytics."""

import json

from app.schemas.analytics import (
    AnalyticsRequest,
    AnalyticsMetadata,
)

from app.schemas.analytics_api import (
    AnalyticsDashboardDetails,
    AnalyticsDashboardAPIResponse,
)

from app.services.cached_analytics_service import (
    cached_analytics_service,
)


class AnalyticsDashboardService:

    def __init__(self):

        self.cached_service = cached_analytics_service

    async def get_dashboard(
        self,
        *,
        request: AnalyticsRequest,
        use_cache: bool = True,
    ) -> AnalyticsDashboardAPIResponse:

        request = AnalyticsRequest.model_validate_json(
            request.model_copy(
                update={
                    "report_type": "overview",
                    "report_format": "json",
                }
            ).model_dump_json()
        )

        result = await self.cached_service.get_report(
            request=request,
            use_cache=use_cache,
        )

        report = result.data

        envelope = json.loads(
            report.content
        )

        if envelope["report_type"] != "overview":

            raise ValueError(
                "Invalid dashboard report type."
            )

        if envelope["interval"] != request.interval:

            raise ValueError(
                "Invalid dashboard interval."
            )

        metadata = AnalyticsMetadata.model_validate_json(
            json.dumps(
                envelope["metadata"]
            )
        )

        if metadata != report.metadata:

            raise ValueError(
                "Dashboard metadata mismatch."
            )

        details = AnalyticsDashboardDetails.model_validate_json(
            json.dumps(
                envelope["data"]
            )
        )

        payment = details.payment_analytics

        prediction = details.prediction_analytics

        recovery = details.recovery_analytics

        outcome = details.outcome_analytics

        response = AnalyticsDashboardAPIResponse(

            metadata=metadata,

            payments=payment.payments,

            revenue=payment.revenue,

            failures=payment.failures,

            predictions=prediction.predictions,

            decisions=recovery.decisions,

            executions=recovery.executions,

            outcomes=outcome.outcomes,

            feedback=outcome.feedback,

            served_from=result.served_from,

            interval=request.interval,

            details=details,
        )

        return AnalyticsDashboardAPIResponse.model_validate_json(
            response.model_dump_json()
        )


analytics_dashboard_service = AnalyticsDashboardService()