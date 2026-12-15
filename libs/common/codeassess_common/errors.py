"""One error envelope for every failure, in every service.

The frontend talks to eight services through one gateway and must never have
to know which one failed. Validation errors, HTTPExceptions, database conflicts,
upstream failures and unhandled exceptions all serialise to:

    {"error": {"code", "message", "field"}, "request_id": "..."}
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from codeassess_common.config import get_settings
from codeassess_common.http import UpstreamError
from codeassess_common.logging import get_logger, request_id_ctx

log = get_logger("errors")


def envelope(code: str, message: str, field: str | None = None) -> dict[str, object]:
    return {
        "error": {"code": code, "message": message, "field": field},
        "request_id": request_id_ctx.get(),
    }


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def _http_error(_: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail
        if isinstance(detail, dict) and "code" in detail:
            body = envelope(
                str(detail.get("code")),
                str(detail.get("message", "")),
                detail.get("field"),  # type: ignore[arg-type]
            )
        else:
            body = envelope(f"http_{exc.status_code}", str(detail))
        return JSONResponse(status_code=exc.status_code, content=body, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        loc = [str(p) for p in first.get("loc", []) if p not in ("body", "query", "path")]
        return JSONResponse(
            status_code=422,
            content=envelope(
                "validation_error", str(first.get("msg", "Invalid request")), ".".join(loc) or None
            ),
        )

    @app.exception_handler(IntegrityError)
    async def _integrity_error(_: Request, exc: IntegrityError) -> JSONResponse:
        log.warning("db.integrity_error", error=str(exc.orig)[:300])
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=envelope("conflict", "That operation conflicts with existing data"),
        )

    @app.exception_handler(UpstreamError)
    async def _upstream_error(_: Request, exc: UpstreamError) -> JSONResponse:
        # A 4xx from another service is usually the user's mistake surfacing
        # through us (no such question, language not allowed): pass it on.
        if exc.is_client_error and isinstance(exc.body, dict) and "error" in exc.body:
            err = exc.body["error"]
            return JSONResponse(
                status_code=exc.status or 400,
                content=envelope(
                    str(err.get("code", "upstream_error")),
                    str(err.get("message", "")),
                    err.get("field"),
                ),
            )
        # Anything else means a dependency is down. Say so plainly, with 503,
        # so clients know a retry may work.
        log.warning("upstream.failed", service=exc.service, status=exc.status, error=str(exc))
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=envelope(
                "dependency_unavailable",
                "A service this request depends on is unavailable. Please try again shortly.",
            ),
        )

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.exception("http.unhandled_exception", error=str(exc))
        message = str(exc) if get_settings().debug else "An unexpected error occurred"
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=envelope("internal_error", message),
        )
