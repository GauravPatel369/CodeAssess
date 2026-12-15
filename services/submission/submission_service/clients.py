"""Clients for the services this one calls."""

from __future__ import annotations

from codeassess_common.http import ServiceClient
from submission_service.config import settings

question_client = ServiceClient("question-service", settings.question_url)
execution_client = ServiceClient(
    "execution-service", settings.execution_url, timeout=settings.execution_timeout_seconds
)
