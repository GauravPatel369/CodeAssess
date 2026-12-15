"""Question service entry point.

uvicorn question_service.main:app --port 8002
"""

from __future__ import annotations

from codeassess_common.app import create_service_app
from question_service import api
from question_service.db import db

app = create_service_app(
    title="CodeAssess question service",
    description="The question bank. Public routes never include the answer key.",
    routers=[(api.router, "/api/v1"), (api.internal, "")],
    db=db,
)
