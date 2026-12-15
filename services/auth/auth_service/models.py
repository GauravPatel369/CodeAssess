"""Auth service schema: users, refresh tokens, and the event inbox."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from codeassess_common.db import (
    NAMING_CONVENTION,
    TYPE_ANNOTATION_MAP,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    pg_enum,
)
from codeassess_common.enums import UserRole
from codeassess_common.outbox import ProcessedEventMixin


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = TYPE_ANNOTATION_MAP


class User(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        pg_enum(UserRole, "user_role"), default=UserRole.STUDENT, nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # A READ-ONLY COPY. The rating service owns ratings; this column is kept
    # up to date from its rating.user_updated events so /auth/me can show the
    # rating without calling another service. rating_version guards against
    # an older event arriving after a newer one.
    rating: Mapped[float] = mapped_column(Float, default=1200.0, nullable=False)
    rating_version: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False, server_default="0"
    )

    __table_args__ = (
        CheckConstraint("position('@' in email) > 1", name="email_shape"),
        CheckConstraint("rating >= 0", name="rating_non_negative"),
        Index("ix_users_active_recent", "created_at", postgresql_where=text("is_active")),
    )


class RefreshToken(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Refresh tokens with rotation and reuse detection.

    Only a SHA-256 of each token is stored. ``family_id`` links every token
    derived from one sign-in; replaying a rotated token revokes the family.
    This foreign key stays: both tables live in this service's database.
    """

    __tablename__ = "refresh_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    family_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replaced_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    user_agent: Mapped[str | None] = mapped_column(String(255))
    ip_address: Mapped[str | None] = mapped_column(String(45))

    __table_args__ = (Index("ix_refresh_tokens_user_active", "user_id", "expires_at"),)


class ProcessedEvent(Base, ProcessedEventMixin):
    __tablename__ = "processed_events"
