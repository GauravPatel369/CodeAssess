from __future__ import annotations

from pydantic import SecretStr

from codeassess_common.config import ServiceSettings, _read_key_file, use_settings


class AuthSettings(ServiceSettings):
    service_name: str = "auth-service"
    # Its own database AND its own login, which can open no other database.
    postgres_db: str = "codeassess_auth"
    postgres_user: str = "codeassess_auth"
    postgres_password: SecretStr = SecretStr("codeassess_auth")

    # The private half of the signing key. Mounted into this service only.
    jwt_private_key_path: str = "infra/keys/jwt_private.pem"
    jwt_private_key: str = ""
    jwt_key_id: str = "codeassess-1"

    access_token_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 14
    password_min_length: int = 10

    def read_private_key(self) -> str:
        if self.jwt_private_key:
            return self.jwt_private_key
        return _read_key_file(self.jwt_private_key_path)


settings = use_settings(AuthSettings())
