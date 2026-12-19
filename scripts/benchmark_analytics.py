"""Benchmark database and cached analytics performance."""

import asyncio
import json

from datetime import datetime, timedelta, timezone

from pathlib import Path

from statistics import median

from time import perf_counter

from app.cache.analytics_cache import analytics_cache

from app.cache.redis_client import (
    check_redis_connection,
    close_redis_connection,
)

from app.db.session import (
    AsyncSessionLocal,
    close_database_connection,
)

from app.schemas.analytics import (
    AnalyticsRequest,
    AnalyticsDateRange,
)

from app.repositories.analytics_performance_repository import (
    AnalyticsPerformanceRepository,
)

from app.services.cached_analytics_service import (
    cached_analytics_service,
)


BENCHMARK_ITERATIONS = 5

REPORT_DIRECTORY = Path(
    "reports/analytics"
)


async def measure(loader, request, use_cache):

    started = perf_counter()

    result = await loader(
        request=request,
        use_cache=use_cache,
    )

    elapsed = (
        perf_counter() - started
    ) * 1000

    return result, elapsed


def summarize(values):

    return {
        "iterations": len(values),
        "minimum_ms": round(min(values), 3),
        "maximum_ms": round(max(values), 3),
        "median_ms": round(median(values), 3),
        "average_ms": round(
            sum(values) / len(values),
            3,
        ),
    }


async def benchmark_operation(
    operation,
    loader,
    request,
):

    database_times = []

    redis_times = []

    try:

        await analytics_cache.invalidate(
            operation=operation,
            request=request,
        )

        cold, cold_time = await measure(
            loader,
            request,
            True,
        )

        if cold.served_from != "DATABASE":

            raise RuntimeError(
                "Expected database cold-cache response."
            )

        for _ in range(BENCHMARK_ITERATIONS):

            database, elapsed = await measure(
                loader,
                request,
                False,
            )

            if database.served_from != "DATABASE":

                raise RuntimeError(
                    "Unexpected benchmark source."
                )

            database_times.append(elapsed)

        # Refresh the cache before warm-cache measurements.
        await analytics_cache.invalidate(
            operation=operation,
            request=request,
        )

        reference, _ = await measure(
            loader,
            request,
            True,
        )

        for _ in range(BENCHMARK_ITERATIONS):

            warm, elapsed = await measure(
                loader,
                request,
                True,
            )

            if warm.served_from != "REDIS":

                raise RuntimeError(
                    "Expected Redis cache hit."
                )

            if warm.data != reference.data:

                raise RuntimeError(
                    "Cached benchmark response mismatch."
                )

            redis_times.append(elapsed)

        database_summary = summarize(
            database_times
        )

        redis_summary = summarize(
            redis_times
        )

        database_median = median(
            database_times
        )

        redis_median = median(
            redis_times
        )

        speedup = (
            database_median / redis_median
            if redis_median > 0
            else None
        )

        reduction = (
            (1 - redis_median / database_median) * 100
            if database_median > 0
            else None
        )

        return {
            "operation": operation,
            "cold_cache_ms": round(cold_time, 3),
            "database": database_summary,
            "redis": redis_summary,
            "speedup": (
                round(speedup, 2)
                if speedup is not None
                else None
            ),
            "latency_reduction_percentage": (
                round(reduction, 2)
                if reduction is not None
                else None
            ),
        }

    finally:

        await analytics_cache.invalidate(
            operation=operation,
            request=request,
        )


async def main():

    print("ANALYTICS PERFORMANCE BENCHMARK\n")

    try:

        if not await check_redis_connection():

            raise RuntimeError(
                "Redis connection unavailable."
            )

        end = datetime.now(timezone.utc)

        request = AnalyticsRequest(
            date_range=AnalyticsDateRange(
                start=end - timedelta(days=30),
                end=end,
            )
        )

        async with AsyncSessionLocal() as session:

            repository = AnalyticsPerformanceRepository(
                session
            )

            database_inspection = (
                await repository.inspect(request)
            )

        operations = (
            (
                "payments",
                cached_analytics_service.get_payments,
            ),
            (
                "time_series",
                cached_analytics_service.get_time_series,
            ),
            (
                "outcomes",
                cached_analytics_service.get_outcomes,
            ),
            (
                "report",
                cached_analytics_service.get_report,
            ),
        )

        results = []

        for operation, loader in operations:

            print(
                f"\nBenchmarking: {operation}"
            )

            result = await benchmark_operation(
                operation,
                loader,
                request,
            )

            results.append(result)

            print(
                json.dumps(
                    result,
                    indent=2,
                )
            )

        report = {
            "generated_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "request": request.model_dump(
                mode="json"
            ),
            "database_inspection": database_inspection,
            "benchmarks": results,
        }

        REPORT_DIRECTORY.mkdir(
            parents=True,
            exist_ok=True,
        )

        filename = (
            REPORT_DIRECTORY
            / "analytics_performance_benchmark.json"
        )

        filename.write_text(
            json.dumps(
                report,
                indent=2,
                default=str,
                allow_nan=False,
            ),
            encoding="utf-8",
        )

        print("\nPOSTGRESQL EXECUTION PLAN")

        print(
            json.dumps(
                database_inspection[
                    "execution_nodes"
                ],
                indent=2,
                default=str,
            )
        )

        print("\n" + "=" * 65)

        print("ANALYTICS PERFORMANCE BENCHMARK")

        print("=" * 65)

        print(
            f"Operations benchmarked : "
            f"{len(results)}"
        )

        print(
            f"Database measurements  : "
            f"{len(results) * BENCHMARK_ITERATIONS}"
        )

        print(
            f"Redis measurements     : "
            f"{len(results) * BENCHMARK_ITERATIONS}"
        )

        print(f"Report                 : {filename}")

        print("Status                 : PASSED")

        return 0

    except Exception as exc:

        print(
            f"Benchmark failed: "
            f"{type(exc).__name__}: {exc}"
        )

        return 1

    finally:

        await close_redis_connection()

        await close_database_connection()


if __name__ == "__main__":

    raise SystemExit(
        asyncio.run(main())
    )