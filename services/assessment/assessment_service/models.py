"""Assessment service schema."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from codeassess_common.db import (
    NAMING_CONVENTION,
    TYPE_ANNOTATION_MAP,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    pg_enum,
)
from codeassess_common.enums import (
    Difficulty,
    QuestionType,
    SessionStatus,
    ViolationAction,
    ViolationKind,
)
from codeassess_common.outbox import ProcessedEventMixin


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = TYPE_ANNOTATION_MAP


class TestSession(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A timed, proctored practice test."""

    __tablename__ = "test_sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    topics: Mapped[list[str]] = mapped_column(
        ARRAY(String(80)), default=list, nullable=False, server_default="{}"
    )
    question_types: Mapped[list[str]] = mapped_column(
        ARRAY(String(20)), default=list, nullable=False, server_default="{}"
    )
    target_difficulty: Mapped[Difficulty | None] = mapped_column(pg_enum(Difficulty, "difficulty"))
    is_adaptive: Mapped[bool] = mapped_column(
        default=False, nullable=False, server_default=text("false")
    )

    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Server-authoritative deadline. Every answer write is re-checked against it.
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set once every drafted answer has been handed to the submission service.
    # Until then the finalise sweep keeps retrying: that call crosses a network
    # and can fail, and an answer must never be silently dropped.
    finalised_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    status: Mapped[SessionStatus] = mapped_column(
        pg_enum(SessionStatus, "session_status"),
        default=SessionStatus.ACTIVE,
        nullable=False,
    )
    violation_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    total_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    max_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    debrief: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, nullable=False, server_default="{}"
    )

    items: Mapped[list[SessionItem]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="SessionItem.ordinal",
        lazy="selectin",
    )
    violations: Mapped[list[Violation]] = relationship(
        back_populates="session", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="window_ordered"),
        CheckConstraint("duration_seconds BETWEEN 60 AND 21600", name="duration_range"),
        CheckConstraint("violation_count >= 0", name="violations_non_negative"),
        Index("ix_test_sessions_user_recent", "user_id", "created_at"),
        Index("ix_test_sessions_expiring", "ends_at", postgresql_where=text("status = 'active'")),
        Index(
            "ix_test_sessions_unfinalised",
            "submitted_at",
            postgresql_where=text("status <> 'active' AND finalised_at IS NULL"),
        ),
    )


class SessionItem(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One question slot inside a session, plus the candidate's working state."""

    __tablename__ = "session_items"

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_sessions.id", ondelete="CASCADE"), nullable=False
    )
    question_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)

    # Snapshot of the question taken at start: the public view, answer key
    # already stripped by the question service. Topic and type are copied out
    # as columns because scoring groups by them.
    question_type: Mapped[QuestionType] = mapped_column(
        pg_enum(QuestionType, "question_type"), nullable=False
    )
    topic: Mapped[str] = mapped_column(String(80), nullable=False)
    question_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, nullable=False, server_default="{}"
    )

    draft_language: Mapped[str | None] = mapped_column(String(20))
    draft_code: Mapped[str] = mapped_column(Text, default="", nullable=False)
    draft_answer: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, nullable=False, server_default="{}"
    )
    last_saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # A submission in the submission service (plain id, no foreign key).
    final_submission_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # None until known: "graded", "failed", or "rejected" (the submission
    # service refused the draft, e.g. no language chosen). Set by events.
    grade_status: Mapped[str | None] = mapped_column(String(20))
    graded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    max_score: Mapped[float] = mapped_column(Float, default=100.0, nullable=False)
    time_spent_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    session: Mapped[TestSession] = relationship(back_populates="items")

    __table_args__ = (
        UniqueConstraint("session_id", "ordinal", name="session_ordinal"),
        # A question may appear only once per session. Events are matched to
        # items by (session_id, question_id), which this makes unambiguous.
        UniqueConstraint("session_id", "question_id", name="session_question"),
        CheckConstraint("score >= 0 AND score <= max_score", name="score_in_range"),
    )

    @property
    def has_draft(self) -> bool:
        return bool(self.draft_code.strip() or self.draft_answer)


class Violation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Immutable proctoring audit trail. Append-only on purpose."""

    __tablename__ = "violations"

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_sessions.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    kind: Mapped[ViolationKind] = mapped_column(
        pg_enum(ViolationKind, "violation_kind"), nullable=False
    )
    action: Mapped[ViolationAction] = mapped_column(
        pg_enum(ViolationAction, "violation_action"), nullable=False
    )
    running_count: Mapped[int] = mapped_column(Integer, nullable=False)
    detail: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, nullable=False, server_default="{}"
    )
    request_id: Mapped[str | None] = mapped_column(String(64))

    session: Mapped[TestSession] = relationship(back_populates="violations")

    __table_args__ = (Index("ix_violations_session_time", "session_id", "created_at"),)


class ProcessedEvent(Base, ProcessedEventMixin):
    __tablename__ = "processed_events"
