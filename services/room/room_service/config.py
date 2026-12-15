from __future__ import annotations

from pydantic import SecretStr

from codeassess_common.config import ServiceSettings, use_settings


class RoomSettings(ServiceSettings):
    service_name: str = "room-service"
    # Its own database AND its own login, which can open no other database.
    postgres_db: str = "codeassess_room"
    postgres_user: str = "codeassess_room"
    postgres_password: SecretStr = SecretStr("codeassess_room")

    room_max_participants: int = 4
    room_idle_timeout_seconds: int = 1800
    # A room "Run" waits on the sandbox.
    execution_timeout_seconds: float = 40.0


settings = use_settings(RoomSettings())
