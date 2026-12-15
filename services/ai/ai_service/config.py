from __future__ import annotations

from typing import Literal

from pydantic import SecretStr

from codeassess_common.config import ServiceSettings, use_settings

AIProvider = Literal["gemini", "ollama", "fake"]


class AISettings(ServiceSettings):
    service_name: str = "ai-service"
    # Its own database AND its own login, which can open no other database.
    postgres_db: str = "codeassess_ai"
    postgres_user: str = "codeassess_ai"
    postgres_password: SecretStr = SecretStr("codeassess_ai")

    ai_provider: AIProvider = "gemini"
    ai_enabled: bool = True
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-2.0-flash"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1"
    ai_request_timeout_seconds: int = 45
    ai_max_output_tokens: int = 2048
    ai_daily_budget_per_user: int = 50


settings = use_settings(AISettings())
