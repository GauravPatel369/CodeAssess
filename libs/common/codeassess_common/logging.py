"""Structured logging with request-scoped correlation IDs.

Every line carries the emitting ``service`` and, while handling a request, the
``request_id``. The request id is forwarded on every internal HTTP call and
copied into every event's ``correlation_id``, so one grep for it returns the
whole causal chain across all services: gateway -> submission -> question ->
execution -> broker -> rating, AI and assessment.
"""

from __future__ import annotations

import logging
import sys
from contextvars import ContextVar
from typing import Any

import structlog

from codeassess_common.config import get_settings

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)
user_id_ctx: ContextVar[str | None] = ContextVar("user_id", default=None)


def _inject_context(_logger: Any, _name: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    event_dict.setdefault("service", get_settings().service_name)
    for key, ctx in (("request_id", request_id_ctx), ("user_id", user_id_ctx)):
        value = ctx.get()
        if value is not None:
            event_dict.setdefault(key, value)
    return event_dict


def configure_logging() -> None:
    """Idempotently configure stdlib logging and structlog."""
    settings = get_settings()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    renderer: Any = (
        structlog.processors.JSONRenderer()
        if settings.log_json
        else structlog.dev.ConsoleRenderer(colors=True)
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            _inject_context,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.UnicodeDecoder(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=True,
    )

    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=level, force=True)
    # Access logs come from our middleware, with the request id attached.
    logging.getLogger("uvicorn.access").disabled = True
    for noisy in ("asyncio", "pika", "docker", "urllib3", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)  # type: ignore[no-any-return]
