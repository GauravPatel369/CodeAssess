"""Execution service entry point.

uvicorn execution_service.main:app --port 8004
"""

from __future__ import annotations

import asyncio
from typing import Any

from codeassess_common.app import create_service_app
from codeassess_common.logging import get_logger
from execution_service import api
from execution_service.config import settings

log = get_logger(__name__)


async def _warm_pool() -> None:
    """Start warm containers before taking traffic, so the first run is fast."""
    if settings.sandbox_backend != "docker":
        return
    from execution_service.sandbox import get_sandbox

    try:
        sandbox = await asyncio.to_thread(get_sandbox)
        await asyncio.to_thread(sandbox.warmup)
        log.info("execution.sandbox_ready", backend=sandbox.capabilities.name)
    except Exception as exc:
        # Readiness will report it; the service still starts so the problem is
        # visible rather than a crash loop.
        log.error("execution.sandbox_warmup_failed", error=str(exc))


async def _destroy_pool() -> None:
    """Without this a restart leaks the whole warm pool of containers."""
    from execution_service.sandbox import reset_sandbox

    await asyncio.to_thread(reset_sandbox)


async def _sandbox_check() -> dict[str, Any]:
    """Report the isolation actually in force: insecure must not look healthy."""
    try:
        from execution_service.sandbox import get_sandbox

        sandbox = await asyncio.to_thread(get_sandbox)
        caps = sandbox.capabilities
        healthy = await asyncio.to_thread(sandbox.healthy)
        return {
            "ok": healthy,
            "backend": caps.name,
            "production_safe": caps.production_safe,
            "warnings": caps.notes if not caps.production_safe else [],
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:200]}


app = create_service_app(
    title="CodeAssess execution service",
    description="Runs untrusted code in hardened containers. Internal only.",
    routers=[(api.router, "")],
    db=None,
    health_checks={"sandbox": _sandbox_check},
    on_startup=_warm_pool,
    on_shutdown=_destroy_pool,
)
