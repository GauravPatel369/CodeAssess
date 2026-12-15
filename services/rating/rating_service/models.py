"""Rating service schema."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    Index,
    Integer,
    MetaData,
    String,
    UniqueConstraint,
    func,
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
from codeassess_common.enums import Difficulty
from codeassess_common.outbox import OutboxEventMixin, ProcessedEventMixin

DEFAULT_RATING = 1200.0


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = TYPE_ANNOTATION_MAP


class UserRating(Base):
    """The source of truth for a user's rating. Created on first result."""

    __tablename__ = "user_ratings"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    rating: Mapped[float] = mapped_column(Float, default=DEFAULT_RATING, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Bumped on every change and sent with rating.user_updated, so a consumer
    # can drop an older update that arrives after a newer one.
    version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (CheckConstraint("rating >= 0", name="rating_non_negative"),)


class QuestionRating(Base):
    """The source of truth for a question's rating and pass statistics."""

    __tablename__ = "question_ratings"

    question_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    rating: Mapped[float] = mapped_column(Float, default=DEFAULT_RATING, nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    pass_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    __table_args__ = (CheckConstraint("pass_count <= attempt_count", name="pass_le_attempt"),)


class TopicMastery(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Per-user, per-topic skill rating."""

    __tablename__ = "topic_mastery"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    topic: Mapped[str] = mapped_column(String(80), nullable=False)
    rating: Mapped[float] = mapped_column(Float, default=DEFAULT_RATING, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    passes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_difficulty: Mapped[Difficulty | None] = mapped_column(pg_enum(Difficulty, "difficulty"))
    last_attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("user_id", "topic", name="user_topic"),
        CheckConstraint("passes <= attempts", name="passes_le_attempts"),
        Index("ix_topic_mastery_user", "user_id", "rating"),
    )


class SolvedQuestion(Base):
    """Questions a user has passed, so adaptive tests can skip them.

    In the monolith this was a query over the submissions table. That table
    is in another service now, so the fact is recorded here as results arrive.
    """

    __tablename__ = "solved_questions"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    question_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    solved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class OutboxEvent(Base, OutboxEventMixin):
    __tablename__ = "outbox_events"


class ProcessedEvent(Base, ProcessedEventMixin):
    __tablename__ = "processed_events"
