from __future__ import annotations

from pydantic import SecretStr

from codeassess_common.config import ServiceSettings, use_settings


class RatingSettings(ServiceSettings):
    service_name: str = "rating-service"
    # Its own database AND its own login, which can open no other database.
    postgres_db: str = "codeassess_rating"
    postgres_user: str = "codeassess_rating"
    postgres_password: SecretStr = SecretStr("codeassess_rating")


settings = use_settings(RatingSettings())
