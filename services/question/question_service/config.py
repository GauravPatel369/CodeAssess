from __future__ import annotations

from pydantic import SecretStr

from codeassess_common.config import ServiceSettings, use_settings


class QuestionSettings(ServiceSettings):
    service_name: str = "question-service"
    # Its own database AND its own login, which can open no other database.
    postgres_db: str = "codeassess_question"
    postgres_user: str = "codeassess_question"
    postgres_password: SecretStr = SecretStr("codeassess_question")


settings = use_settings(QuestionSettings())
