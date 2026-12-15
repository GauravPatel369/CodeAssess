"""FastAPI application factory, health probes and request middleware.

Every service is built the same way, so the cross-cutting behaviour (request
ids, the error envelope, health endpoints, clean shutdown) cannot drift
between them.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from starlette.middleware.base import BaseHTTPMiddleware

from codeassess_common.config import get_settings
from codeassess_common.db import Database
from codeassess_common.errors import register_exception_handlers
from codeassess_common.http import ServiceClient
from codeassess_common.logging import configure_logging, get_logger, request_id_ctx, user_id_ctx
from codeassess_common.schemas import Health

log = get_logger("http")

HealthCheck = Callable[[], Awaitable[dict[str, Any]]]


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Correlation id per request, plus one access-log line."""

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # The gateway sets X-Request-ID; other services forward it. So one id
        # follows a request through every hop.
        incoming = request.headers.get("x-request-id", "").strip()[:64]
        request_id = incoming or uuid.uuid4().hex
        request_id_ctx.set(request_id)
        user_id_ctx.set(None)
        request.state.request_id = request_id

        started = time.perf_counter()
        response = await call_next(request)
        route = getattr(request.scope.get("route"), "path", None) or "unmatched"
        response.headers["x-request-id"] = request_id
        if not route.startswith("/health"):
            log.info(
                "http.request",
                method=request.method,
                route=route,
                status=response.status_code,
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
            )
        return response


def health_router(db: Database | None, checks: dict[str, HealthCheck] | None = None) -> APIRouter:
    """Liveness and readiness.

    Liveness never touches a dependency (failing it means "restart me").
    Readiness checks this service's own database and any extra checks it
    registers; it does NOT check other services, or one outage would cascade
    into every service reporting itself unready.
    """
    router = APIRouter(tags=["health"])
    extra = checks or {}

    async def _database() -> dict[str, Any]:
        if db is None:
            return {"ok": True, "detail": "no database"}
        started = time.perf_counter()
        try:
            async with db.async_engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return {"ok": True, "latency_ms": round((time.perf_counter() - started) * 1000, 2)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)[:200]}

    @router.get("/health/live", summary="Liveness probe")
    async def live() -> dict[str, str]:
        return {"status": "ok", "service": get_settings().service_name}

    @router.get("/health/ready", response_model=Health, summary="Readiness probe")
    async def ready(response: Response) -> Health:
        settings = get_settings()
        names = ["database", *extra.keys()]
        results = await asyncio.gather(_database(), *(fn() for fn in extra.values()))
        report = dict(zip(names, results, strict=True))
        ok = bool(report["database"].get("ok"))
        if not ok:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return Health(
            status="ready" if ok else "not_ready",
            service=settings.service_name,
            version=settings.version,
            environment=settings.environment,
            checks=report,
        )

    return router


def create_service_app(
    *,
    title: str,
    description: str,
    routers: Sequence[tuple[APIRouter, str]],
    db: Database | None,
    clients: Sequence[ServiceClient] = (),
    health_checks: dict[str, HealthCheck] | None = None,
    on_startup: Callable[[], Awaitable[None]] | None = None,
    on_shutdown: Callable[[], Awaitable[None]] | None = None,
) -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        configure_logging()
        log.info("app.starting", service=settings.service_name, environment=settings.environment)
        if on_startup:
            await on_startup()
        yield
        if on_shutdown:
            await on_shutdown()
        for client in clients:
            await client.aclose()
        if db is not None:
            await db.dispose()
        log.info("app.stopped", service=settings.service_name)

    production = settings.environment == "production"
    app = FastAPI(
        title=title,
        description=description,
        version=settings.version,
        lifespan=lifespan,
        docs_url=None if production else "/docs",
        redoc_url=None,
        openapi_url=None if production else "/openapi.json",
    )
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )
    register_exception_handlers(app)

    app.include_router(health_router(db, health_checks))
    for router, prefix in routers:
        app.include_router(router, prefix=prefix)

    @app.get("/", include_in_schema=False)
    async def root() -> dict[str, str]:
        return {"service": settings.service_name, "version": settings.version, "docs": "/docs"}

    return app
