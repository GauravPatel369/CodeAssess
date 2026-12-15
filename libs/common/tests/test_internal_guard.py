"""/internal routes: only callers holding the internal token get in."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from codeassess_common.auth import InternalOnly
from codeassess_common.config import get_settings

app = FastAPI()


@app.get("/internal/ping", dependencies=[InternalOnly])
def ping() -> dict[str, str]:
    return {"ok": "yes"}


client = TestClient(app)
TOKEN = get_settings().internal_service_token.get_secret_value()


def test_a_caller_with_the_token_gets_in() -> None:
    assert client.get("/internal/ping", headers={"X-Internal-Token": TOKEN}).status_code == 200


def test_no_token_looks_like_no_route() -> None:
    """404, not 401: an outsider learns nothing about what exists here."""
    assert client.get("/internal/ping").status_code == 404


def test_a_wrong_token_looks_like_no_route() -> None:
    assert client.get("/internal/ping", headers={"X-Internal-Token": "guess"}).status_code == 404
