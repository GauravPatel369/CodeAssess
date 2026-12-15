from __future__ import annotations

from pydantic import SecretStr

from codeassess_common.config import ServiceSettings, use_settings


class SubmissionSettings(ServiceSettings):
    service_name: str = "submission-service"
    # Its own database AND its own login, which can open no other database.
    postgres_db: str = "codeassess_submission"
    postgres_user: str = "codeassess_submission"
    postgres_password: SecretStr = SecretStr("codeassess_submission")

    submission_max_attempts: int = 3
    # A RUNNING row older than this is presumed orphaned by a dead grader.
    # Must exceed the slowest legitimate evaluation (cases x sandbox timeout).
    reaper_after_seconds: int = 280
    # Grading waits on the execution service, which runs every test case.
    execution_timeout_seconds: float = 240.0


settings = use_settings(SubmissionSettings())
