"""Verify analytics cache behavior and database fallback."""

import asyncio

from copy import deepcopy

from datetime import datetime, timedelta, timezone

from uuid import uuid4

from app.cache.analytics_cache import (
    AnalyticsCache,
    analytics_cache,
)

from app.cache.cache_service import cache_service

from app.cache.redis_client import (
    check_redis_connection,
    close_redis_connection,
)

from app.core.analytics_policy import analytics_policy

from app.db.session import close_database_connection

from app.schemas.analytics import (
    AnalyticsRequest,
    AnalyticsDateRange,
)

from app.schemas.analytics_report import (
    PaymentTimeSeriesResponse,
)

from app.services.analytics_time_series_service import (
    analytics_time_series_service,
)

from app.services.cached_analytics_service import (
    CachedAnalyticsService,
    cached_analytics_service,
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

    def rejects(self, description, operation):

        try:

            operation()

        except (ValueError, TypeError):

            self.check(description, True)

        else:

            self.check(description, False)

    def finish(self):

        print("\n" + "=" * 65)
        print("ANALYTICS CACHE VERIFICATION")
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


class MemoryCache:

    def __init__(self):

        self.values = {}
        self.ttls = {}

    async def get(self, key):

        return deepcopy(
            self.values.get(key)
        )

    async def set(self, key, value, ttl):

        self.values[key] = deepcopy(value)
        self.ttls[key] = ttl

        return True

    async def delete(self, key):

        existed = key in self.values

        self.values.pop(key, None)
        self.ttls.pop(key, None)

        return existed

    async def get_ttl(self, key):

        return self.ttls.get(key, -2)


class UnavailableCache:

    async def get(self, key):

        return None

    async def set(self, key, value, ttl):

        return False

    async def delete(self, key):

        return False

    async def get_ttl(self, key):

        return None


def make_request():

    end = datetime.now(timezone.utc)

    return AnalyticsRequest(
        date_range=AnalyticsDateRange(
            start=end - timedelta(days=30),
            end=end,
        )
    )


def update_request(request, **changes):

    return AnalyticsRequest.model_validate_json(
        request.model_copy(
            update=changes
        ).model_dump_json()
    )


def verify_keys(v):

    request = make_request()

    key = analytics_cache.build_key(
        "payments",
        request,
    )

    v.check(
        "Analytics cache enabled",
        analytics_policy.cache_enabled is True,
    )

    v.check(
        "Configured cache TTL",
        analytics_cache.ttl == 300,
    )

    v.check(
        "Environment-specific analytics key",
        key.startswith("payment_recovery:")
        and ":analytics:" in key,
    )

    v.check(
        "Deterministic cache key",
        key == analytics_cache.build_key(
            "payments",
            request,
        ),
    )

    v.check(
        "Operation isolation",
        key != analytics_cache.build_key(
            "outcomes",
            request,
        ),
    )

    for field, value in (
        ("interval", "week"),
        ("report_type", "revenue"),
        ("report_format", "csv"),
        ("limit", 50),
        ("offset", 10),
    ):

        changed = update_request(
            request,
            **{field: value},
        )

        v.check(
            f"Cache identity includes {field}",
            key != analytics_cache.build_key(
                "payments",
                changed,
            ),
        )

    changed = update_request(
        request,
        date_range=AnalyticsDateRange(
            start=request.date_range.start,
            end=request.date_range.end
            + timedelta(seconds=1),
        ),
    )

    v.check(
        "Date range isolation",
        key != analytics_cache.build_key(
            "payments",
            changed,
        ),
    )

    v.rejects(
        "Unsupported cache operation rejected",
        lambda: analytics_cache.build_key(
            "invalid",
            request,
        ),
    )


async def verify_controlled(v, request, response):

    backend = MemoryCache()

    cache = AnalyticsCache(
        backend=backend
    )

    service = CachedAnalyticsService(
        cache=cache
    )

    calls = 0

    async def loader(*, request):

        nonlocal calls

        calls += 1

        return response

    async def fetch(use_cache=True):

        return await service.fetch(
            operation="time_series",
            request=request,
            response_model=PaymentTimeSeriesResponse,
            loader=loader,
            use_cache=use_cache,
        )

    first = await fetch()

    v.check(
        "Cold cache database response",
        first.served_from == "DATABASE",
    )

    v.check(
        "Cold cache invokes loader",
        calls == 1,
    )

    second = await fetch()

    v.check(
        "Warm cache Redis response",
        second.served_from == "REDIS",
    )

    v.check(
        "Warm cache avoids database loader",
        calls == 1,
    )

    v.check(
        "Cached response equality",
        first.data == second.data,
    )

    v.check(
        "Original database provenance preserved",
        second.data.metadata.source == "DATABASE",
    )

    ttl = await cache.get_ttl(
        operation="time_series",
        request=request,
    )

    v.check(
        "Positive bounded cache TTL",
        ttl is not None and 0 < ttl <= 300,
    )

    bypass = await fetch(
        use_cache=False
    )

    v.check(
        "Cache bypass uses database",
        bypass.served_from == "DATABASE",
    )

    v.check(
        "Cache bypass invokes loader",
        calls == 2,
    )

    key = cache.build_key(
        "time_series",
        request,
    )

    original = deepcopy(
        backend.values[key]
    )

    corruptions = (
        ("version", "INVALID"),
        ("key", "INVALID"),
        ("operation", "payments"),
        ("response_model", "INVALID"),
        ("data", {}),
    )

    for field, value in corruptions:

        envelope = deepcopy(original)

        envelope[field] = value

        backend.values[key] = envelope

        before = calls

        result = await fetch()

        v.check(
            f"Invalid cache rejected: {field}",
            result.served_from == "DATABASE"
            and calls == before + 1,
        )

    envelope = deepcopy(original)

    envelope["data"]["metadata"][
        "execution_authorized"
    ] = True

    backend.values[key] = envelope

    result = await fetch()

    v.check(
        "Unsafe cached response rejected",
        result.served_from == "DATABASE"
        and result.data.metadata.execution_authorized
        is False,
    )

    envelope = deepcopy(original)

    envelope["data"]["metadata"][
        "generated_at"
    ] = (
        datetime.now(timezone.utc)
        - timedelta(seconds=301)
    ).isoformat()

    backend.values[key] = envelope

    result = await fetch()

    v.check(
        "Expired cached response rejected",
        result.served_from == "DATABASE",
    )

    envelope = deepcopy(original)

    envelope["data"]["interval"] = "week"

    backend.values[key] = envelope

    result = await fetch()

    v.check(
        "Mismatched interval rejected",
        result.served_from == "DATABASE",
    )

    removed = await cache.invalidate(
        operation="time_series",
        request=request,
    )

    v.check(
        "Targeted cache invalidation",
        removed is True,
    )

    result = await fetch()

    v.check(
        "Invalidated cache reloads database",
        result.served_from == "DATABASE",
    )

    cache.enabled = False

    result = await fetch()

    v.check(
        "Disabled cache uses database",
        result.served_from == "DATABASE",
    )

    unavailable = CachedAnalyticsService(
        cache=AnalyticsCache(
            backend=UnavailableCache()
        )
    )

    result = await unavailable.fetch(
        operation="time_series",
        request=request,
        response_model=PaymentTimeSeriesResponse,
        loader=loader,
    )

    v.check(
        "Unavailable cache database fallback",
        result.served_from == "DATABASE",
    )

    v.check(
        "Fallback response remains valid",
        result.data == response,
    )


async def verify_redis(v, request):

    service = cached_analytics_service

    v.check(
        "Redis connection available",
        await check_redis_connection(),
    )

    try:

        await service.invalidate(
            operation="time_series",
            request=request,
        )

        cold = await service.get_time_series(
            request=request,
        )

        v.check(
            "Real Redis cold cache",
            cold.served_from == "DATABASE",
        )

        warm = await service.get_time_series(
            request=request,
        )

        v.check(
            "Real Redis warm cache",
            warm.served_from == "REDIS",
        )

        v.check(
            "Real Redis response equality",
            cold.data == warm.data,
        )

        ttl = await analytics_cache.get_ttl(
            operation="time_series",
            request=request,
        )

        v.check(
            "Real Redis TTL",
            ttl is not None and 0 < ttl <= 300,
        )

        key = analytics_cache.build_key(
            "time_series",
            request,
        )

        v.check(
            "Real Redis key exists",
            await cache_service.exists(key),
        )

        await cache_service.set(
            key,
            {"invalid": True},
            ttl=300,
        )

        repaired = await service.get_time_series(
            request=request,
        )

        v.check(
            "Real Redis corrupted entry fallback",
            repaired.served_from == "DATABASE",
        )

        warm = await service.get_time_series(
            request=request,
        )

        v.check(
            "Real Redis corrupted entry repaired",
            warm.served_from == "REDIS",
        )

        removed = await service.invalidate(
            operation="time_series",
            request=request,
        )

        v.check(
            "Real Redis targeted invalidation",
            removed is True,
        )

        v.check(
            "Invalidated Redis key removed",
            not await cache_service.exists(key),
        )

    finally:

        await service.invalidate(
            operation="time_series",
            request=request,
        )

    expiration_key = (
        f"{key}_test_{uuid4().hex}"
    )

    try:

        stored = await cache_service.set(
            expiration_key,
            {"test": True},
            ttl=1,
        )

        v.check(
            "Short-lived Redis test key created",
            stored is True,
        )

        await asyncio.sleep(1.5)

        v.check(
            "Redis automatic expiration",
            await cache_service.get(
                expiration_key
            ) is None,
        )

    finally:

        await cache_service.delete(
            expiration_key
        )


async def verify_operations(v, request):

    operations = (
        (
            "payments",
            cached_analytics_service.get_payments,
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

    for operation, loader in operations:

        try:

            await analytics_cache.invalidate(
                operation=operation,
                request=request,
            )

            cold = await loader(
                request=request
            )

            warm = await loader(
                request=request
            )

            v.check(
                f"{operation}: database cold cache",
                cold.served_from == "DATABASE",
            )

            v.check(
                f"{operation}: Redis warm cache",
                warm.served_from == "REDIS",
            )

            v.check(
                f"{operation}: response equality",
                cold.data == warm.data,
            )

        finally:

            await analytics_cache.invalidate(
                operation=operation,
                request=request,
            )


async def main():

    verification = Verification()

    print("ANALYTICS CACHE VERIFICATION\n")

    try:

        verify_keys(verification)

        request = make_request()

        response = (
            await analytics_time_series_service.get_analytics(
                request=request
            )
        )

        await verify_controlled(
            verification,
            request,
            response,
        )

        await verify_redis(
            verification,
            request,
        )

        await verify_operations(
            verification,
            request,
        )

    except Exception as exc:

        verification.check(
            f"Unexpected error: "
            f"{type(exc).__name__}: {exc}",
            False,
        )

    finally:

        await close_redis_connection()

        await close_database_connection()

    return verification.finish()


if __name__ == "__main__":

    raise SystemExit(
        asyncio.run(main())
    )