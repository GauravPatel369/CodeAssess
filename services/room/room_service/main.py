"""Room service entry point.

uvicorn room_service.main:app --port 8008
"""

from __future__ import annotations

from codeassess_common.app import create_service_app
from room_service import api, ws
from room_service.clients import execution_client, question_client
from room_service.db import db

app = create_service_app(
    title="CodeAssess room service",
    description="Live interview rooms: an operation log in Postgres, fan-out over WebSocket.",
    routers=[(api.router, "/api/v1"), (ws.router, "")],
    db=db,
    clients=[question_client, execution_client],
)
