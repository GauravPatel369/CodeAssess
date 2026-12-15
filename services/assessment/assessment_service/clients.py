from __future__ import annotations

from assessment_service.config import settings
from codeassess_common.http import ServiceClient

question_client = ServiceClient("question-service", settings.question_url)
rating_client = ServiceClient("rating-service", settings.rating_url)
submission_client = ServiceClient("submission-service", settings.submission_url)
