"""Rating service entry point.

uvicorn rating_service.main:app --port 8006
"""

from __future__ import annotations

from codeassess_common.app import create_service_app
from rating_service import api
from rating_service.db import db

app = create_service_app(
    title="CodeAssess rating service",
    description="Elo ratings and topic mastery, driven by submission.graded events.",
    routers=[(api.router, "/api/v1"), (api.internal, "")],
    db=db,
)
