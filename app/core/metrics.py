"""Lightweight Prometheus HTTP instrumentation with bounded route-template labels."""

from __future__ import annotations

import time

from fastapi import FastAPI, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

HTTP_LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)

HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total HTTP requests processed by user-service",
    ["method", "path", "status_code"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path"],
    buckets=HTTP_LATENCY_BUCKETS,
)


def resolve_route_template(request: Request) -> str:
    """Returns matched FastAPI route template (never raw URLs, IDs, or emails)."""
    route = request.scope.get("route")
    route_path = getattr(route, "path", None)
    if isinstance(route_path, str) and route_path:
        return route_path
    return "unmatched"


def register_metrics(app: FastAPI) -> None:
    if getattr(app.state, "_metrics_registered", False):
        return
    app.state._metrics_registered = True

    @app.middleware("http")
    async def prometheus_http_middleware(request: Request, call_next):
        start = time.perf_counter()
        status_code = "500"
        try:
            response = await call_next(request)
            status_code = str(response.status_code)
            return response
        finally:
            route_template = resolve_route_template(request)
            if route_template != "/metrics":
                elapsed = max(0.0, time.perf_counter() - start)
                method = request.method.upper()
                HTTP_REQUESTS_TOTAL.labels(
                    method=method,
                    path=route_template,
                    status_code=status_code,
                ).inc()
                HTTP_REQUEST_DURATION_SECONDS.labels(
                    method=method,
                    path=route_template,
                ).observe(elapsed)

    @app.get("/metrics", include_in_schema=False)
    def metrics_endpoint() -> Response:
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
