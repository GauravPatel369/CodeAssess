"""Client for synchronous calls between services.

Every call carries the internal token and the current request id, has a hard
timeout, and turns transport failures into ``UpstreamError``. A service that
calls another must decide what to do when it is down; this module makes sure
that decision is forced, by never hanging and never returning half a result.

What it deliberately does not do: retry. Retrying a non-idempotent call (create
a submission) can duplicate work. Callers that need retries make the call
idempotent first (an idempotency key) and retry explicitly.
"""

from __future__ import annotations

from typing import Any

import httpx

from codeassess_common.config import get_settings
from codeassess_common.logging import get_logger, request_id_ctx

log = get_logger(__name__)


class UpstreamError(Exception):
    """Another service failed, timed out or refused the request.

    ``status`` is the upstream HTTP status, or None if it could not be reached.
    A 4xx from upstream carries its error envelope in ``body`` so the caller
    can pass a meaningful message to the user.
    """

    def __init__(
        self, service: str, message: str, *, status: int | None = None, body: Any = None
    ) -> None:
        super().__init__(f"{service}: {message}")
        self.service = service
        self.status = status
        self.body = body

    @property
    def is_client_error(self) -> bool:
        return self.status is not None and 400 <= self.status < 500


def _headers() -> dict[str, str]:
    settings = get_settings()
    headers = {
        "X-Internal-Token": settings.internal_service_token.get_secret_value(),
        "User-Agent": f"codeassess/{settings.service_name}",
    }
    request_id = request_id_ctx.get()
    if request_id:
        headers["X-Request-ID"] = request_id
    return headers


def _decode(service: str, response: httpx.Response, allow_404: bool) -> Any:
    if response.status_code == 404 and allow_404:
        return None
    if response.status_code >= 400:
        try:
            body = response.json()
        except ValueError:
            body = response.text[:500]
        raise UpstreamError(
            service, f"HTTP {response.status_code}", status=response.status_code, body=body
        )
    if response.status_code == 204 or not response.content:
        return None
    return response.json()


class ServiceClient:
    """Calls one service. Build one per target and reuse it."""

    def __init__(self, service: str, base_url: str, *, timeout: float | None = None) -> None:
        self.service = service
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout or get_settings().internal_timeout_seconds
        self._async: httpx.AsyncClient | None = None
        self._sync: httpx.Client | None = None

    # ----------------------------------------------------------------- async --

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: Any = None,
        allow_404: bool = False,
    ) -> Any:
        if self._async is None:
            self._async = httpx.AsyncClient(base_url=self.base_url, timeout=self.timeout)
        try:
            response = await self._async.request(
                method, path, json=json, params=params, headers=_headers()
            )
        except httpx.HTTPError as exc:
            log.warning("upstream.unreachable", service=self.service, path=path, error=str(exc))
            raise UpstreamError(self.service, f"unreachable: {exc.__class__.__name__}") from exc
        return _decode(self.service, response, allow_404)

    async def get(self, path: str, **kw: Any) -> Any:
        return await self.request("GET", path, **kw)

    async def post(self, path: str, **kw: Any) -> Any:
        return await self.request("POST", path, **kw)

    # ------------------------------------------------------------------ sync --

    def request_sync(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: Any = None,
        allow_404: bool = False,
    ) -> Any:
        if self._sync is None:
            self._sync = httpx.Client(base_url=self.base_url, timeout=self.timeout)
        try:
            response = self._sync.request(
                method, path, json=json, params=params, headers=_headers()
            )
        except httpx.HTTPError as exc:
            log.warning("upstream.unreachable", service=self.service, path=path, error=str(exc))
            raise UpstreamError(self.service, f"unreachable: {exc.__class__.__name__}") from exc
        return _decode(self.service, response, allow_404)

    def get_sync(self, path: str, **kw: Any) -> Any:
        return self.request_sync("GET", path, **kw)

    def post_sync(self, path: str, **kw: Any) -> Any:
        return self.request_sync("POST", path, **kw)

    # ------------------------------------------------------------- lifecycle --

    async def aclose(self) -> None:
        if self._async is not None:
            await self._async.aclose()
            self._async = None
        if self._sync is not None:
            self._sync.close()
            self._sync = None
