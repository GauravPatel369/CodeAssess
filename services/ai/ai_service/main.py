"""AI service entry point.

uvicorn ai_service.main:app --port 8007
"""

from __future__ import annotations

from ai_service import api
from ai_service.clients import question_client, submission_client
from ai_service.db import db
from codeassess_common.app import create_service_app

app = create_service_app(
    title="CodeAssess AI service",
    description="Code review and hints. Optional: grading never depends on it.",
    routers=[(api.router, "/api/v1")],
    db=db,
    clients=[question_client, submission_client],
)
