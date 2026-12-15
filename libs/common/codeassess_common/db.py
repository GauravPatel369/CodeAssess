"""Database plumbing, one instance per service.

Each service declares its own ``Base`` (its own MetaData) and constructs one
``Database`` pointed at its own Postgres database. Nothing here is shared at
runtime: two services importing this module still talk to two databases.

Two engines on purpose (docs/adr/0003): asyncpg for the request path, psycopg
for the synchronous workers and Alembic.
"""

from __future__ import annotations

import enum
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime
from functools import cached_property
from typing import Any, TypeVar

from sqlalchemy import DateTime, create_engine, func
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import NullPool

from codeassess_common.config import ServiceSettings

# Explicit naming convention: without it Alembic emits unnamed constraints that
# a downgrade cannot drop.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

TYPE_ANNOTATION_MAP: dict[Any, Any] = {
    dict[str, Any]: JSONB,
    list[Any]: JSONB,
}

E = TypeVar("E", bound=enum.Enum)


def pg_enum(enum_cls: type[E], name: str) -> SAEnum:
    """Native Postgres ENUM that stores the member VALUE, not its NAME.

    By default SQLAlchemy persists ``SessionStatus.ACTIVE`` as ``'ACTIVE'``.
    A partial index predicate written as ``WHERE status = 'active'`` then
    matches nothing, silently, forever. See docs/14-bugs-found.md #1.
    """
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=True,
        values_callable=lambda cls: [member.value for member in cls],
        validate_strings=True,
    )


class UUIDPrimaryKeyMixin:
    """UUID keys: mintable anywhere, and not an enumerable count of activity."""

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


class TimestampMixin:
    """Server-side timestamps: clock authority stays with Postgres."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Database:
    """Engines and session scopes for one service's database."""

    def __init__(self, settings: ServiceSettings) -> None:
        self.settings = settings

    # ------------------------------------------------------------- engines --

    @cached_property
    def async_engine(self) -> AsyncEngine:
        s = self.settings
        if s.environment == "test":
            # An asyncpg pool is bound to the loop that created it; tests run
            # more than one loop.
            return create_async_engine(s.async_database_url, poolclass=NullPool)
        return create_async_engine(
            s.async_database_url,
            echo=s.db_echo,
            pool_size=s.db_pool_size,
            max_overflow=s.db_max_overflow,
            pool_recycle=1800,
            pool_pre_ping=True,
            connect_args={
                "statement_cache_size": 0,
                "server_settings": {"application_name": s.service_name},
            },
        )

    @cached_property
    def async_sessions(self) -> async_sessionmaker[AsyncSession]:
        return async_sessionmaker(
            bind=self.async_engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )

    @cached_property
    def sync_engine(self) -> Engine:
        return create_engine(
            self.settings.sync_database_url,
            echo=self.settings.db_echo,
            # Workers are separate processes; a pool inherited across fork()
            # is a classic source of "connection already closed".
            poolclass=NullPool,
            connect_args={"application_name": f"{self.settings.service_name}-worker"},
        )

    @cached_property
    def sync_sessions(self) -> sessionmaker[Session]:
        return sessionmaker(bind=self.sync_engine, expire_on_commit=False, autoflush=False)

    # ------------------------------------------------------------- scopes ---

    async def get_session(self) -> AsyncIterator[AsyncSession]:
        """FastAPI dependency: one transaction per request.

        Committed on success, rolled back on any exception, so a handler that
        raises halfway cannot leave a partial write behind.
        """
        async with self.async_sessions() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise
            else:
                await session.commit()

    @asynccontextmanager
    async def async_scope(self) -> AsyncIterator[AsyncSession]:
        async with self.async_sessions() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise
            else:
                await session.commit()

    @contextmanager
    def sync_scope(self) -> Iterator[Session]:
        session = self.sync_sessions()
        try:
            yield session
        except Exception:
            session.rollback()
            raise
        else:
            session.commit()
        finally:
            session.close()

    async def dispose(self) -> None:
        if "async_engine" in self.__dict__:
            await self.async_engine.dispose()
