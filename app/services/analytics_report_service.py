"""Generate JSON and CSV analytics reports."""

import csv
import io
import json

from app.schemas.analytics import AnalyticsRequest

from app.schemas.analytics_report import (
    AnalyticsReportResult,
)

from app.services.analytics_aggregation_service import (
    analytics_aggregation_service,
)

from app.services.payment_analytics_service import (
    payment_analytics_service,
)

from app.services.prediction_analytics_service import (
    prediction_analytics_service,
)

from app.services.recovery_analytics_service import (
    recovery_analytics_service,
)

from app.services.outcome_analytics_service import (
    outcome_analytics_service,
)

from app.services.analytics_time_series_service import (
    analytics_time_series_service,
)


class AnalyticsReportService:

    def __init__(self):

        self.aggregation = analytics_aggregation_service

    @staticmethod
    def safe_csv_value(value):

        if value is None:

            return ""

        if isinstance(value, bool):

            return str(value).lower()

        if isinstance(value, str):

            if value.lstrip().startswith(
                ("=", "+", "-", "@")
            ) or value.startswith(
                ("\t", "\r", "\n")
            ):

                return "'" + value

        return value

    def flatten(
        self,
        value,
        path="",
    ):

        if isinstance(value, dict):

            if not value:

                yield path, "{}"

            for key, item in value.items():

                next_path = (
                    f"{path}.{key}"
                    if path
                    else key
                )

                yield from self.flatten(
                    item,
                    next_path,
                )

        elif isinstance(value, list):

            if not value:

                yield path, "[]"

            for index, item in enumerate(value):

                yield from self.flatten(

                    item,

                    f"{path}[{index}]",
                )

        else:

            yield path, value

    def serialize_csv(
        self,
        payload: dict,
    ) -> str:

        output = io.StringIO(newline="")

        writer = csv.writer(
            output,
            lineterminator="\r\n",
        )

        writer.writerow(
            ["metric", "value"]
        )

        for path, value in self.flatten(payload):

            writer.writerow([

                self.safe_csv_value(path),

                self.safe_csv_value(value),
            ])

        return output.getvalue()

    def serialize_time_series_csv(
        self,
        series,
    ) -> str:

        output = io.StringIO(newline="")

        fields = [

            "bucket_start",

            "bucket_end",

            "total_payments",

            "successful_payments",

            "failed_payments",

            "other_payments",

            "payment_success_rate",

            "payment_failure_rate",

            "successful_payment_value_paise",

            "failed_payment_value_paise",

            "verified_recovered_amount_paise",
        ]

        writer = csv.DictWriter(

            output,

            fieldnames=fields,

            lineterminator="\r\n",
        )

        writer.writeheader()

        for point in series.points:

            data = point.model_dump(mode="json")

            writer.writerow({

                field: self.safe_csv_value(
                    data[field]
                )

                for field in fields
            })

        return output.getvalue()

    async def collect_payload(
        self,
        request: AnalyticsRequest,
    ) -> dict:

        report_type = request.report_type

        if report_type in (

            "payments",

            "revenue",

            "failures",
        ):

            result = await payment_analytics_service.get_analytics(

                request=request
            )

            data = result.model_dump(mode="json")

            sections = {

                "payments": (

                    "payments",

                    "orders",

                    "payment_status_distribution",

                    "payment_method_distribution",
                ),

                "revenue": (

                    "revenue",

                    "orders",
                ),

                "failures": (

                    "failures",

                    "failure_reason_distribution",

                    "failure_code_distribution",

                    "diagnosis_status_distribution",
                ),
            }

            payload = {

                "metadata": data["metadata"],

                "reporting_basis": data["reporting_basis"],
            }

            for section in sections[report_type]:

                payload[section] = data[section]

            if report_type in ("payments", "revenue"):

                series = (
                    await analytics_time_series_service.get_analytics(

                        request=request
                    )
                )

                payload["time_series"] = (
                    series.model_dump(mode="json")
                )

            return payload

        if report_type == "predictions":

            result = (
                await prediction_analytics_service.get_analytics(

                    request=request
                )
            )

            return result.model_dump(mode="json")

        if report_type in (

            "recovery_decisions",

            "recovery_executions",
        ):

            result = (
                await recovery_analytics_service.get_analytics(

                    request=request
                )
            )

            return result.model_dump(mode="json")

        if report_type in (

            "recovery_outcomes",

            "feedback",

            "learning",
        ):

            result = (
                await outcome_analytics_service.get_analytics(

                    request=request
                )
            )

            return result.model_dump(mode="json")

        if report_type == "overview":

            payments = (
                await payment_analytics_service.get_analytics(

                    request=request
                )
            )

            predictions = (
                await prediction_analytics_service.get_analytics(

                    request=request
                )
            )

            recovery = (
                await recovery_analytics_service.get_analytics(

                    request=request
                )
            )

            outcomes = (
                await outcome_analytics_service.get_analytics(

                    request=request
                )
            )

            series = (
                await analytics_time_series_service.get_analytics(

                    request=request
                )
            )

            return {

                "payment_analytics": (
                    payments.model_dump(mode="json")
                ),

                "prediction_analytics": (
                    predictions.model_dump(mode="json")
                ),

                "recovery_analytics": (
                    recovery.model_dump(mode="json")
                ),

                "outcome_analytics": (
                    outcomes.model_dump(mode="json")
                ),

                "time_series": (
                    series.model_dump(mode="json")
                ),
            }

        raise ValueError(
            "Unsupported analytics report type."
        )

    def build_report(
        self,
        *,
        request: AnalyticsRequest,
        payload: dict,
        source: str,
    ) -> AnalyticsReportResult:

        metadata = self.aggregation.build_metadata(

            date_range=request.date_range,

            source=source,

            currency=request.currency,
        )

        envelope = {

            "metadata": metadata.model_dump(mode="json"),

            "report_type": request.report_type,

            "interval": request.interval,

            "data": payload,
        }

        if request.report_format == "json":

            content = json.dumps(

                envelope,

                ensure_ascii=False,

                allow_nan=False,

                indent=2,
            )

            content_type = "application/json"

        elif request.report_format == "csv":

            content = self.serialize_csv(
                envelope
            )

            content_type = "text/csv"

        else:

            raise ValueError(
                "Unsupported report format."
            )

        filename = (

            f"{request.report_type}_"

            f"{request.date_range.start:%Y%m%d}_"

            f"{request.date_range.end:%Y%m%d}."

            f"{request.report_format}"
        )

        result = AnalyticsReportResult(

            metadata=metadata,

            report_type=request.report_type,

            report_format=request.report_format,

            filename=filename,

            content_type=content_type,

            content=content,
        )

        return AnalyticsReportResult.model_validate_json(

            result.model_dump_json()
        )

    async def generate_report(
        self,
        *,
        request: AnalyticsRequest,
    ) -> AnalyticsReportResult:

        request = AnalyticsRequest.model_validate_json(

            request.model_dump_json()
        )

        payload = await self.collect_payload(
            request
        )

        return self.build_report(

            request=request,

            payload=payload,

            source="DATABASE",
        )


analytics_report_service = AnalyticsReportService()