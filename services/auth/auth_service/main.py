"""Auth service entry point.

uvicorn auth_service.main:app --port 8001
"""

from __future__ import annotations

from auth_service import api
from auth_service.db import db
from codeassess_common.app import create_service_app

app = create_service_app(
    title="CodeAssess auth service",
    description="Accounts, sign-in, and refresh-token rotation with reuse detection.",
    routers=[(api.router, "/api/v1"), (api.internal, "")],
    db=db,
)
