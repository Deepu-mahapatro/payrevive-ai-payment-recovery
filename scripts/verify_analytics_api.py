"""Verify analytics dashboard and reporting REST APIs."""

import argparse
import asyncio
import csv
import io

from datetime import datetime, timedelta, timezone

import httpx

from app.schemas.analytics_api import (
    AnalyticsDashboardAPIResponse,
)


REPORT_TYPES = (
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

    def finish(self):

        print("\n" + "=" * 65)

        print("ANALYTICS REST API VERIFICATION")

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


def make_parameters():

    end = datetime.now(timezone.utc)

    start = end - timedelta(days=30)

    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "currency": "INR",
        "interval": "day",
        "use_cache": "true",
    }


async def verify_openapi(v, client):

    response = await client.get(
        "/openapi.json"
    )

    v.check(
        "OpenAPI available",
        response.status_code == 200,
    )

    response.raise_for_status()

    paths = response.json()["paths"]

    v.check(
        "Dashboard endpoint registered",
        "/api/v1/analytics/dashboard" in paths,
    )

    v.check(
        "Reports endpoint registered",
        "/api/v1/analytics/reports" in paths,
    )

    v.check(
        "Dashboard GET operation registered",
        "get" in paths.get(
            "/api/v1/analytics/dashboard",
            {},
        ),
    )

    v.check(
        "Reports GET operation registered",
        "get" in paths.get(
            "/api/v1/analytics/reports",
            {},
        ),
    )

    v.check(
        "Analytics routes are read-only",
        all(
            set(paths.get(path, {})) == {"get"}
            for path in (
                "/api/v1/analytics/dashboard",
                "/api/v1/analytics/reports",
            )
        ),
    )


async def verify_dashboard(v, client, parameters):

    path = "/api/v1/analytics/dashboard"

    first = await client.get(
        path,
        params=parameters,
    )

    v.check(
        "Dashboard HTTP 200",
        first.status_code == 200,
    )

    first.raise_for_status()

    v.check(
        "Dashboard JSON content type",
        first.headers["content-type"].startswith(
            "application/json"
        ),
    )

    dashboard = AnalyticsDashboardAPIResponse.model_validate_json(
        first.text
    )

    v.check(
        "Dashboard response schema validated",
        isinstance(
            dashboard,
            AnalyticsDashboardAPIResponse,
        ),
    )

    v.check(
        "Dashboard database provenance",
        dashboard.metadata.source == "DATABASE",
    )

    v.check(
        "Dashboard cold cache",
        dashboard.served_from == "DATABASE",
    )

    v.check(
        "Dashboard source header",
        first.headers.get("X-Analytics-Source")
        == dashboard.served_from,
    )

    v.check(
        "Dashboard browser cache disabled",
        first.headers.get("Cache-Control")
        == "no-store",
    )

    v.check(
        "Dashboard currency",
        dashboard.metadata.currency == "INR",
    )

    v.check(
        "Dashboard interval",
        dashboard.interval == "day",
    )

    v.check(
        "Dashboard read-only policy",
        dashboard.metadata.read_only is True,
    )

    v.check(
        "Dashboard simulation policy",
        dashboard.metadata.simulation_only is True,
    )

    v.check(
        "Dashboard execution prohibited",
        dashboard.metadata.execution_authorized is False,
    )

    v.check(
        "Dashboard learning disabled",
        dashboard.metadata.live_learning_enabled is False,
    )

    v.check(
        "Dashboard deployment unapproved",
        dashboard.metadata.deployment_status
        == "NOT_APPROVED",
    )

    v.check(
        "Dashboard recovered revenue zero",
        dashboard.revenue.verified_recovered_amount_paise
        == 0,
    )

    v.check(
        "Dashboard recovery success unavailable",
        dashboard.outcomes.recovery_success_rate is None,
    )

    v.check(
        "Dashboard detailed payment summary",
        dashboard.payments
        == dashboard.details.payment_analytics.payments,
    )

    v.check(
        "Dashboard time-series available",
        len(dashboard.details.time_series.points) > 0,
    )

    v.check(
        "Dashboard snapshot limitation disclosed",
        dashboard.snapshot_consistency
        == "INDEPENDENT_DATABASE_SNAPSHOTS",
    )

    second = await client.get(
        path,
        params=parameters,
    )

    v.check(
        "Dashboard warm request HTTP 200",
        second.status_code == 200,
    )

    second.raise_for_status()

    warm = AnalyticsDashboardAPIResponse.model_validate_json(
        second.text
    )

    v.check(
        "Dashboard warm cache Redis",
        warm.served_from == "REDIS",
    )

    v.check(
        "Dashboard Redis header",
        second.headers.get("X-Analytics-Source")
        == "REDIS",
    )

    v.check(
        "Dashboard cached data unchanged",
        dashboard.model_dump(
            exclude={"served_from"}
        )
        == warm.model_dump(
            exclude={"served_from"}
        ),
    )

    bypass_parameters = {
        **parameters,
        "use_cache": "false",
    }

    bypass = await client.get(
        path,
        params=bypass_parameters,
    )

    v.check(
        "Dashboard bypass HTTP 200",
        bypass.status_code == 200,
    )

    bypass.raise_for_status()

    v.check(
        "Dashboard bypass uses database",
        bypass.headers.get("X-Analytics-Source")
        == "DATABASE",
    )

    print("\nDASHBOARD SUMMARY")

    print(
        dashboard.model_dump_json(
            indent=2,
            exclude={"details"},
        )
    )


async def verify_intervals(v, client, parameters):

    for interval in ("week", "month"):

        response = await client.get(
            "/api/v1/analytics/dashboard",
            params={
                **parameters,
                "interval": interval,
            },
        )

        v.check(
            f"Dashboard {interval} HTTP 200",
            response.status_code == 200,
        )

        response.raise_for_status()

        result = AnalyticsDashboardAPIResponse.model_validate_json(
            response.text
        )

        v.check(
            f"Dashboard {interval} interval",
            result.interval == interval
            and result.details.time_series.interval
            == interval,
        )


async def verify_reports(v, client, parameters):

    path = "/api/v1/analytics/reports"

    for report_type in REPORT_TYPES:

        response = await client.get(
            path,
            params={
                **parameters,
                "report_type": report_type,
                "report_format": "json",
            },
        )

        v.check(
            f"JSON report HTTP 200: {report_type}",
            response.status_code == 200,
        )

        response.raise_for_status()

        payload = response.json()

        v.check(
            f"JSON report identity: {report_type}",
            payload["report_type"] == report_type,
        )

        v.check(
            f"JSON report content: {report_type}",
            bool(payload["data"]),
        )

        v.check(
            f"JSON report content type: {report_type}",
            response.headers["content-type"].startswith(
                "application/json"
            ),
        )

        v.check(
            f"JSON report safety: {report_type}",
            payload["metadata"]["source"] == "DATABASE"
            and payload["metadata"]["read_only"] is True
            and payload["metadata"]["execution_authorized"]
            is False
            and payload["metadata"]["live_learning_enabled"]
            is False,
        )

        csv_response = await client.get(
            path,
            params={
                **parameters,
                "report_type": report_type,
                "report_format": "csv",
            },
        )

        v.check(
            f"CSV report HTTP 200: {report_type}",
            csv_response.status_code == 200,
        )

        csv_response.raise_for_status()

        v.check(
            f"CSV report content type: {report_type}",
            csv_response.headers[
                "content-type"
            ].startswith("text/csv"),
        )

        disposition = csv_response.headers.get(
            "Content-Disposition",
            "",
        )

        v.check(
            f"CSV attachment: {report_type}",
            disposition.startswith("attachment;")
            and f'filename="{report_type}_' in disposition
            and '.csv"' in disposition,
        )

        rows = list(
            csv.DictReader(
                io.StringIO(csv_response.text)
            )
        )

        v.check(
            f"CSV report content: {report_type}",
            bool(rows)
            and set(rows[0]) == {"metric", "value"},
        )


async def verify_invalid_requests(v, client):

    dashboard = "/api/v1/analytics/dashboard"

    reports = "/api/v1/analytics/reports"

    cases = (
        (
            dashboard,
            {"currency": "USD"},
            "Unsupported currency",
        ),
        (
            dashboard,
            {"interval": "year"},
            "Unsupported interval",
        ),
        (
            dashboard,
            {"start": "invalid"},
            "Invalid datetime",
        ),
        (
            dashboard,
            {"start": "2026-01-01T00:00:00Z"},
            "Missing end timestamp",
        ),
        (
            dashboard,
            {"end": "2026-01-01T00:00:00Z"},
            "Missing start timestamp",
        ),
        (
            dashboard,
            {
                "start": "2026-01-01T00:00:00",
                "end": "2026-01-02T00:00:00",
            },
            "Timezone missing",
        ),
        (
            dashboard,
            {
                "start": "2026-01-02T00:00:00Z",
                "end": "2026-01-01T00:00:00Z",
            },
            "Reversed date range",
        ),
        (
            dashboard,
            {
                "start": "2026-01-01T00:00:00Z",
                "end": "2026-01-01T00:00:00Z",
            },
            "Empty date range",
        ),
        (
            dashboard,
            {
                "start": "2020-01-01T00:00:00Z",
                "end": "2026-01-01T00:00:00Z",
            },
            "Excessive date range",
        ),
        (
            dashboard,
            {"use_cache": "invalid"},
            "Invalid cache flag",
        ),
        (
            reports,
            {"report_type": "invalid"},
            "Unsupported report type",
        ),
        (
            reports,
            {"report_format": "xml"},
            "Unsupported report format",
        ),
    )

    for path, parameters, description in cases:

        response = await client.get(
            path,
            params=parameters,
        )

        v.check(
            f"Invalid request rejected: {description}",
            response.status_code == 422,
        )


async def verify_empty_range(v, client):

    response = await client.get(
        "/api/v1/analytics/dashboard",
        params={
            "start": "1900-01-01T00:00:00Z",
            "end": "1900-01-03T00:00:00Z",
            "interval": "day",
            "use_cache": "false",
        },
    )

    v.check(
        "Empty range HTTP 200",
        response.status_code == 200,
    )

    response.raise_for_status()

    result = AnalyticsDashboardAPIResponse.model_validate_json(
        response.text
    )

    checks = (
        (
            "Empty range payments",
            result.payments.total_payments == 0,
        ),
        (
            "Empty range success rate",
            result.payments.payment_success_rate is None,
        ),
        (
            "Empty range failure rate",
            result.payments.payment_failure_rate is None,
        ),
        (
            "Empty range recovered revenue",
            result.revenue.verified_recovered_amount_paise
            == 0,
        ),
        (
            "Empty range predictions",
            result.predictions.total_predictions == 0,
        ),
        (
            "Empty range decisions",
            result.decisions.total_recovery_decisions == 0,
        ),
        (
            "Empty range executions",
            result.executions.total_recovery_executions == 0,
        ),
        (
            "Empty range outcomes",
            result.outcomes.total_recovery_outcomes == 0,
        ),
        (
            "Empty range feedback",
            result.feedback.total_feedback_records == 0,
        ),
        (
            "Empty range time-series buckets",
            len(result.details.time_series.points) == 2
            and all(
                point.total_payments == 0
                for point in result.details.time_series.points
            ),
        ),
    )

    for description, condition in checks:

        v.check(
            description,
            condition,
        )


async def main(base_url):

    verification = Verification()

    print("ANALYTICS REST API VERIFICATION\n")

    print(f"Base URL: {base_url}\n")

    try:

        async with httpx.AsyncClient(
            base_url=base_url,
            timeout=180.0,
        ) as client:

            parameters = make_parameters()

            await verify_openapi(
                verification,
                client,
            )

            await verify_dashboard(
                verification,
                client,
                parameters,
            )

            await verify_intervals(
                verification,
                client,
                parameters,
            )

            await verify_reports(
                verification,
                client,
                parameters,
            )

            await verify_invalid_requests(
                verification,
                client,
            )

            await verify_empty_range(
                verification,
                client,
            )

    except Exception as exc:

        verification.check(
            f"Unexpected error: "
            f"{type(exc).__name__}: {exc}",
            False,
        )

    return verification.finish()


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8001",
    )

    arguments = parser.parse_args()

    raise SystemExit(
        asyncio.run(
            main(arguments.base_url)
        )
    )