from __future__ import annotations

from ai_service.config import settings
from codeassess_common.http import ServiceClient

question_client = ServiceClient("question-service", settings.question_url)
submission_client = ServiceClient("submission-service", settings.submission_url)
