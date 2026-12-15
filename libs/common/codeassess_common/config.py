"""Configuration shared by every service.

Each service subclasses ``ServiceSettings`` with its own fields and registers
the instance with ``use_settings()`` when its config module is imported. The
shared modules (logging, errors, token verification, the HTTP client) read the
registered instance through ``get_settings()``, so they behave correctly in
whichever service imported them.

All values come from the environment (12-factor) and are validated at import,
so a misconfigured deployment fails at boot, not at the first request that
touches the bad value.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal, TypeVar

from pydantic import Field, SecretStr, computed_field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["local", "test", "staging", "production"]

DEV_INTERNAL_TOKEN = "dev-only-internal-token-do-not-ship-0123456789"  # noqa: S105


class ServiceSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env", "../../.env"),
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        extra="ignore",
    )

    # ---------------------------------------------------------------- app ---
    service_name: str = "codeassess"
    environment: Environment = "local"
    debug: bool = False
    # Also the JWT issuer (lower-cased), so every service agrees on it.
    app_name: str = "CodeAssess"
    api_v1_prefix: str = "/api/v1"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    version: str = "0.2.0"

    # ----------------------------------------------------------- database ---
    # Every service points at its OWN database. In local compose they share
    # one Postgres server, but each has a separate database and login, so no
    # service can read another's tables even by accident.
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str = "codeassess"
    postgres_password: SecretStr = SecretStr("codeassess")
    postgres_db: str = "codeassess"
    db_pool_size: int = 10
    db_max_overflow: int = 10
    db_echo: bool = False

    @computed_field  # type: ignore[prop-decorator]
    @property
    def async_database_url(self) -> str:
        """DSN for the request path (asyncpg)."""
        pw = self.postgres_password.get_secret_value()
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{pw}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def sync_database_url(self) -> str:
        """DSN for workers and Alembic (psycopg). See docs/adr/0003."""
        pw = self.postgres_password.get_secret_value()
        return (
            f"postgresql+psycopg://{self.postgres_user}:{pw}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    # ------------------------------------------------------------- tokens ---
    # Only the auth service holds the PRIVATE key. Every other service gets the
    # public key and can verify a token without calling anyone, and without
    # being able to mint one. That is the reason for RS256 over HS256 here: a
    # shared HMAC secret would let every service forge tokens.
    jwt_algorithm: str = "RS256"
    jwt_public_key_path: str = "infra/keys/jwt_public.pem"
    # Inline PEM alternative, mainly for tests.
    jwt_public_key: str = ""

    # ----------------------------------------------- service-to-service ---
    # Sent on every internal call and checked by /internal/* routes. The
    # gateway never forwards /internal, so these routes are unreachable from
    # outside; the token is the second lock on the same door. Production would
    # use mTLS or a service mesh identity instead.
    internal_service_token: SecretStr = SecretStr(DEV_INTERNAL_TOKEN)
    internal_timeout_seconds: float = 10.0

    auth_url: str = "http://localhost:8001"
    question_url: str = "http://localhost:8002"
    submission_url: str = "http://localhost:8003"
    execution_url: str = "http://localhost:8004"
    assessment_url: str = "http://localhost:8005"
    rating_url: str = "http://localhost:8006"
    ai_url: str = "http://localhost:8007"
    room_url: str = "http://localhost:8008"

    # ------------------------------------------------------------- broker ---
    rabbitmq_url: str = "amqp://codeassess:codeassess@localhost:5672/%2F"
    events_exchange: str = "codeassess.events"
    # A message that fails this many deliveries is dead-lettered instead of
    # cycling forever (the poison-message problem, again).
    event_max_deliveries: int = 5

    # ------------------------------------------------------ observability ---
    log_level: str = "INFO"
    log_json: bool = True

    @model_validator(mode="after")
    def _refuse_dev_secrets_outside_local(self) -> ServiceSettings:
        if self.environment in ("local", "test"):
            return self
        token = self.internal_service_token.get_secret_value()
        if token == DEV_INTERNAL_TOKEN or len(token.encode()) < 32:
            raise ValueError(
                "INTERNAL_SERVICE_TOKEN must be set to a random value of at least 32 bytes "
                "outside local development"
            )
        return self

    def read_public_key(self) -> str:
        if self.jwt_public_key:
            return self.jwt_public_key
        return _read_key_file(self.jwt_public_key_path)


@lru_cache(maxsize=8)
def _read_key_file(path: str) -> str:
    candidate = Path(path)
    if not candidate.is_absolute() and not candidate.exists():
        # Allow running a service from its own folder in local development.
        for parent in Path.cwd().parents:
            if (parent / path).exists():
                candidate = parent / path
                break
    try:
        return candidate.read_text()
    except FileNotFoundError as exc:
        raise RuntimeError(
            f"JWT key file not found at {path!r}. Generate the key pair with "
            "`python scripts/generate_keys.py` and set JWT_PUBLIC_KEY_PATH."
        ) from exc


_active: ServiceSettings | None = None

S = TypeVar("S", bound=ServiceSettings)


def use_settings(settings: S) -> S:
    """Register this process's settings for the shared modules."""
    global _active
    _active = settings
    return settings


def get_settings() -> ServiceSettings:
    global _active
    if _active is None:
        _active = ServiceSettings()
    return _active
