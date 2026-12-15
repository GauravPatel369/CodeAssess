"""Assessment service entry point.

uvicorn assessment_service.main:app --port 8005
"""

from __future__ import annotations

from assessment_service import api
from assessment_service.clients import question_client, rating_client, submission_client
from assessment_service.db import db
from codeassess_common.app import create_service_app

app = create_service_app(
    title="CodeAssess assessment service",
    description="Timed, proctored tests. The server owns the clock.",
    routers=[(api.router, "/api/v1")],
    db=db,
    clients=[question_client, rating_client, submission_client],
)
