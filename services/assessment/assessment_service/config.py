from __future__ import annotations

from pydantic import SecretStr

from codeassess_common.config import ServiceSettings, use_settings


class AssessmentSettings(ServiceSettings):
    service_name: str = "assessment-service"
    # Its own database AND its own login, which can open no other database.
    postgres_db: str = "codeassess_assessment"
    postgres_user: str = "codeassess_assessment"
    postgres_password: SecretStr = SecretStr("codeassess_assessment")

    # Warn on the first two violations, auto-submit on the third.
    violation_limit: int = 3


settings = use_settings(AssessmentSettings())
