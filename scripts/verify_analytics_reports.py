"""Verify time-series analytics and report generation."""

import asyncio
import csv
import io
import json

from copy import deepcopy

from datetime import datetime, timedelta, timezone

from decimal import Decimal

from app.db.session import close_database_connection

from app.schemas.analytics import (
    AnalyticsRequest,
    AnalyticsDateRange,
)

from app.schemas.analytics_report import (
    PaymentTimeSeriesResponse,
    AnalyticsReportResult,
)

from app.services.analytics_time_series_service import (
    analytics_time_series_service,
)

from app.services.analytics_report_service import (
    analytics_report_service,
)

from app.services.payment_analytics_service import (
    payment_analytics_service,
)


series_service = analytics_time_series_service

report_service = analytics_report_service


class Verification:

    def __init__(self):

        self.passed = 0

        self.failed = 0

    def check(self, description, condition):

        if condition:

            self.passed += 1

            print(f"[PASSED] {description}")

        else:

            self.failed += 1

            print(f"[FAILED] {description}")

    def rejects(self, description, operation):

        try:

            operation()

        except (ValueError, TypeError):

            self.check(description, True)

        else:

            self.check(description, False)

    def finish(self):

        print("\n" + "=" * 65)

        print("ANALYTICS REPORT VERIFICATION")

        print("=" * 65)

        print(
            f"Total checks  : "
            f"{self.passed + self.failed}"
        )

        print(f"Passed        : {self.passed}")

        print(f"Failed        : {self.failed}")

        print(
            "Status        : "
            + (
                "PASSED"
                if self.failed == 0
                else "FAILED"
            )
        )

        return 0 if self.failed == 0 else 1


def timestamp(
    year,
    month,
    day,
    hour=0,
):

    return datetime(

        year,

        month,

        day,

        hour,

        tzinfo=timezone.utc,
    )


def make_request(
    start=None,
    end=None,
    interval="day",
    report_type="overview",
    report_format="json",
):

    return AnalyticsRequest(

        date_range=AnalyticsDateRange(

            start=start or timestamp(2026, 1, 1),

            end=end or timestamp(2026, 1, 5),
        ),

        interval=interval,

        report_type=report_type,

        report_format=report_format,
    )


def controlled_rows():

    return [

        {

            "bucket_start": timestamp(2026, 1, 1),

            "total_payments": 100,

            "successful_payments": 80,

            "failed_payments": 15,

            "successful_payment_value_paise": 800000,

            "failed_payment_value_paise": 150000,
        },

        {

            "bucket_start": timestamp(2026, 1, 3),

            "total_payments": 50,

            "successful_payments": 35,

            "failed_payments": 10,

            "successful_payment_value_paise": 350000,

            "failed_payment_value_paise": 100000,
        },
    ]


def build_series(rows, request=None):

    return series_service.build_response(

        request=request or make_request(),

        rows=rows,

        source="CONTROLLED_TEST",
    )


def verify_controlled(v):

    result = build_series(
        controlled_rows()
    )

    checks = (

        (
            "Four daily buckets",
            len(result.points) == 4,
        ),

        (
            "Total payments",
            result.totals.total_payments == 150,
        ),

        (
            "Successful payments",
            result.totals.successful_payments == 115,
        ),

        (
            "Failed payments",
            result.totals.failed_payments == 25,
        ),

        (
            "Other payments",
            result.totals.other_payments == 10,
        ),

        (
            "Weighted success rate",
            result.totals.payment_success_rate
            == Decimal("76.67"),
        ),

        (
            "Weighted failure rate",
            result.totals.payment_failure_rate
            == Decimal("16.67"),
        ),

        (
            "Successful payment value",
            result.successful_payment_value_paise
            == 1150000,
        ),

        (
            "Failed payment value",
            result.failed_payment_value_paise
            == 250000,
        ),

        (
            "First bucket success rate",
            result.points[0].payment_success_rate
            == Decimal("80.00"),
        ),

        (
            "Missing bucket zero-filled",
            result.points[1].total_payments == 0,
        ),

        (
            "Missing bucket success rate unavailable",
            result.points[1].payment_success_rate is None,
        ),

        (
            "Missing bucket failure rate unavailable",
            result.points[1].payment_failure_rate is None,
        ),

        (
            "Third bucket payment count",
            result.points[2].total_payments == 50,
        ),

        (
            "Final bucket zero-filled",
            result.points[3].total_payments == 0,
        ),

        (
            "Recovered revenue remains zero",
            result.verified_recovered_amount_paise == 0,
        ),

        (
            "Controlled source",
            result.metadata.source == "CONTROLLED_TEST",
        ),

        (
            "Read-only analytics",
            result.metadata.read_only is True,
        ),

        (
            "Learning disabled",
            result.metadata.live_learning_enabled is False,
        ),

        (
            "Time-series JSON round-trip",
            PaymentTimeSeriesResponse.model_validate_json(
                result.model_dump_json()
            ) == result,
        ),
    )

    for description, condition in checks:

        v.check(description, condition)

    print("\nCONTROLLED TIME-SERIES ANALYTICS")

    print(result.model_dump_json(indent=2))


def verify_boundaries(v):

    weekly = build_series(

        [],

        make_request(

            start=timestamp(2026, 1, 1),

            end=timestamp(2026, 1, 15),

            interval="week",
        ),
    )

    monthly = build_series(

        [],

        make_request(

            start=timestamp(2026, 1, 15),

            end=timestamp(2026, 4, 10),

            interval="month",
        ),
    )

    partial = build_series(

        [],

        make_request(

            start=timestamp(2026, 1, 1, 12),

            end=timestamp(2026, 1, 3, 6),
        ),
    )

    year_change = build_series(

        [],

        make_request(

            start=timestamp(2026, 12, 1),

            end=timestamp(2027, 2, 1),

            interval="month",
        ),
    )

    checks = (

        (
            "Weekly bucket count",
            len(weekly.points) == 3,
        ),

        (
            "Weekly first bucket clipped",
            weekly.points[0].bucket_start
            == timestamp(2026, 1, 1),
        ),

        (
            "Weekly Monday boundary",
            weekly.points[0].bucket_end
            == timestamp(2026, 1, 5),
        ),

        (
            "Monthly bucket count",
            len(monthly.points) == 4,
        ),

        (
            "Monthly first bucket clipped",
            monthly.points[0].bucket_start
            == timestamp(2026, 1, 15),
        ),

        (
            "February calendar boundary",
            monthly.points[1].bucket_end
            == timestamp(2026, 3, 1),
        ),

        (
            "Monthly final bucket clipped",
            monthly.points[-1].bucket_end
            == timestamp(2026, 4, 10),
        ),

        (
            "Partial daily bucket count",
            len(partial.points) == 3,
        ),

        (
            "Partial start preserved",
            partial.points[0].bucket_start
            == timestamp(2026, 1, 1, 12),
        ),

        (
            "Partial end preserved",
            partial.points[-1].bucket_end
            == timestamp(2026, 1, 3, 6),
        ),

        (
            "Year rollover bucket count",
            len(year_change.points) == 2,
        ),

        (
            "December to January rollover",
            year_change.points[0].bucket_end
            == timestamp(2027, 1, 1),
        ),

        (
            "Empty total payments",
            monthly.totals.total_payments == 0,
        ),

        (
            "Empty overall success rate",
            monthly.totals.payment_success_rate is None,
        ),
    )

    for description, condition in checks:

        v.check(description, condition)


def verify_invalid(v):

    cases = (

        ("total_payments", -1),

        ("successful_payments", 101),

        ("failed_payments", 101),

        ("successful_payment_value_paise", -1),

        ("failed_payment_value_paise", -1),

        ("total_payments", True),

        ("successful_payment_value_paise", 1.5),

        (
            "bucket_start",
            timestamp(2026, 1, 1, 12),
        ),

        (
            "bucket_start",
            timestamp(2025, 12, 1),
        ),
    )

    for field, value in cases:

        rows = controlled_rows()

        rows[0][field] = value

        v.rejects(

            f"Invalid bucket rejected: {field}={value}",

            lambda rows=rows: build_series(rows),
        )

    rows = controlled_rows()

    rows.append(
        deepcopy(rows[0])
    )

    v.rejects(

        "Duplicate bucket rejected",

        lambda: build_series(rows),
    )

    v.rejects(

        "Naive timestamp rejected",

        lambda: series_service.floor_bucket(

            datetime(2026, 1, 1),

            "day",
        ),
    )

    v.rejects(

        "Unsupported interval rejected",

        lambda: series_service.floor_bucket(

            timestamp(2026, 1, 1),

            "year",
        ),
    )


def verify_serialization(v):

    series = build_series(
        controlled_rows()
    )

    payload = series.model_dump(
        mode="json"
    )

    json_report = report_service.build_report(

        request=make_request(
            report_format="json"
        ),

        payload=payload,

        source="CONTROLLED_TEST",
    )

    csv_report = report_service.build_report(

        request=make_request(
            report_format="csv"
        ),

        payload=payload,

        source="CONTROLLED_TEST",
    )

    parsed_json = json.loads(
        json_report.content
    )

    parsed_csv = list(

        csv.DictReader(
            io.StringIO(csv_report.content)
        )
    )

    table_csv = report_service.serialize_time_series_csv(
        series
    )

    table_rows = list(

        csv.DictReader(
            io.StringIO(table_csv)
        )
    )

    checks = (

        (
            "JSON content type",
            json_report.content_type == "application/json",
        ),

        (
            "JSON filename",
            json_report.filename.endswith(".json"),
        ),

        (
            "JSON payload preserved",
            parsed_json["data"] == payload,
        ),

        (
            "CSV content type",
            csv_report.content_type == "text/csv",
        ),

        (
            "CSV filename",
            csv_report.filename.endswith(".csv"),
        ),

        (
            "CSV rows generated",
            len(parsed_csv) > 0,
        ),

        (
            "CSV metric columns",
            set(parsed_csv[0]) == {"metric", "value"},
        ),

        (
            "Tabular CSV bucket count",
            len(table_rows) == 4,
        ),

        (
            "Tabular CSV first payment count",
            table_rows[0]["total_payments"] == "100",
        ),

        (
            "Tabular CSV empty rate",
            table_rows[1]["payment_success_rate"] == "",
        ),

        (
            "Formula injection protection",
            report_service.safe_csv_value("=1+1")
            == "'=1+1",
        ),

        (
            "Formula whitespace protection",
            report_service.safe_csv_value("  @SUM(A1)")
            == "'  @SUM(A1)",
        ),

        (
            "Null CSV value",
            report_service.safe_csv_value(None) == "",
        ),

        (
            "JSON report schema round-trip",
            AnalyticsReportResult.model_validate_json(
                json_report.model_dump_json()
            ) == json_report,
        ),

        (
            "CSV report schema round-trip",
            AnalyticsReportResult.model_validate_json(
                csv_report.model_dump_json()
            ) == csv_report,
        ),
    )

    for description, condition in checks:

        v.check(description, condition)

    print("\nCONTROLLED TABULAR CSV")

    print(table_csv)


async def verify_database(v):

    request = AnalyticsRequest()

    series = await series_service.get_analytics(

        request=request
    )

    payments = await payment_analytics_service.get_analytics(

        request=request
    )

    checks = (

        (
            "Database time-series source",
            series.metadata.source == "DATABASE",
        ),

        (
            "Database total payments reconciliation",
            series.totals.total_payments
            == payments.payments.total_payments,
        ),

        (
            "Database successful payments reconciliation",
            series.totals.successful_payments
            == payments.payments.successful_payments,
        ),

        (
            "Database failed payments reconciliation",
            series.totals.failed_payments
            == payments.payments.failed_payments,
        ),

        (
            "Database successful value reconciliation",
            series.successful_payment_value_paise
            == payments.revenue.successful_payment_value_paise,
        ),

        (
            "Database failed value reconciliation",
            series.failed_payment_value_paise
            == payments.revenue.failed_payment_value_paise,
        ),

        (
            "Database success rate reconciliation",
            series.totals.payment_success_rate
            == payments.payments.payment_success_rate,
        ),

        (
            "Database failure rate reconciliation",
            series.totals.payment_failure_rate
            == payments.payments.payment_failure_rate,
        ),

        (
            "Database recovered revenue zero",
            series.verified_recovered_amount_paise == 0,
        ),

        (
            "Database time-series JSON round-trip",
            PaymentTimeSeriesResponse.model_validate_json(
                series.model_dump_json()
            ) == series,
        ),
    )

    for description, condition in checks:

        v.check(description, condition)

    for interval in ("week", "month"):

        alternate = AnalyticsRequest(

            date_range=request.date_range,

            interval=interval,
        )

        result = await series_service.get_analytics(

            request=alternate
        )

        v.check(

            f"Database {interval} payment totals",

            result.totals == series.totals,
        )

        v.check(

            f"Database {interval} payment values",

            result.successful_payment_value_paise
            == series.successful_payment_value_paise

            and result.failed_payment_value_paise
            == series.failed_payment_value_paise,
        )

    empty_request = make_request(

        start=timestamp(1900, 1, 1),

        end=timestamp(1900, 1, 3),
    )

    empty = await series_service.get_analytics(

        request=empty_request
    )

    v.check(

        "Empty database date range",

        empty.totals.total_payments == 0,
    )

    v.check(

        "Empty database zero-filled buckets",

        len(empty.points) == 2

        and all(

            point.total_payments == 0

            for point in empty.points
        ),
    )

    v.check(

        "Empty database success rate",

        empty.totals.payment_success_rate is None,
    )


async def verify_reports(v):

    report_types = (

        "overview",

        "payments",

        "revenue",

        "failures",

        "predictions",

        "recovery_decisions",

        "recovery_executions",

        "recovery_outcomes",

        "feedback",

        "learning",
    )

    base = AnalyticsRequest()

    for report_type in report_types:

        request = AnalyticsRequest(

            date_range=base.date_range,

            report_type=report_type,

            report_format="json",
        )

        report = await report_service.generate_report(

            request=request
        )

        parsed = json.loads(
            report.content
        )

        v.check(

            f"Database JSON report: {report_type}",

            parsed["report_type"] == report_type

            and bool(parsed["data"])

            and report.metadata.source == "DATABASE",
        )

        csv_request = AnalyticsRequest(

            date_range=base.date_range,

            report_type=report_type,

            report_format="csv",
        )

        # Reuse the same database-derived payload to
        # verify the alternate serialization format.
        csv_report = report_service.build_report(

            request=csv_request,

            payload=parsed["data"],

            source="DATABASE",
        )

        rows = list(

            csv.DictReader(

                io.StringIO(csv_report.content)
            )
        )

        v.check(

            f"Database CSV report: {report_type}",

            len(rows) > 0

            and csv_report.content_type == "text/csv",
        )

        v.check(

            f"Report safety: {report_type}",

            report.metadata.read_only is True

            and report.metadata.execution_authorized is False

            and report.metadata.live_learning_enabled is False,
        )


async def main():

    verification = Verification()

    print("ANALYTICS REPORT VERIFICATION\n")

    try:

        verify_controlled(verification)

        verify_boundaries(verification)

        verify_invalid(verification)

        verify_serialization(verification)

        await verify_database(verification)

        await verify_reports(verification)

    except Exception as exc:

        verification.check(

            f"Unexpected error: "
            f"{type(exc).__name__}: {exc}",

            False,
        )

    finally:

        await close_database_connection()

    return verification.finish()


if __name__ == "__main__":

    raise SystemExit(
        asyncio.run(main())
    )