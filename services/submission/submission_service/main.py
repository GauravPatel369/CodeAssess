"""Submission service entry point.

uvicorn submission_service.main:app --port 8003
"""

from __future__ import annotations

from codeassess_common.app import create_service_app
from submission_service import api
from submission_service.clients import execution_client, question_client
from submission_service.db import db

app = create_service_app(
    title="CodeAssess submission service",
    description="Accepts answers (202) and grades them off the request path.",
    routers=[(api.router, "/api/v1"), (api.internal, "")],
    db=db,
    clients=[question_client, execution_client],
)
