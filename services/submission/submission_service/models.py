"""Submission service schema."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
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
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from codeassess_common.db import (
    NAMING_CONVENTION,
    TYPE_ANNOTATION_MAP,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    pg_enum,
)
from codeassess_common.enums import QuestionType, SubmissionStatus, TestCaseOutcome
from codeassess_common.outbox import OutboxEventMixin, ProcessedEventMixin


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = TYPE_ANNOTATION_MAP


class Submission(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One evaluated attempt at a question.

    A row in QUEUED *is* the queue entry, so the INSERT that accepts a
    submission is also what schedules it:

        queued -> running -> completed | failed
                     `-> (grader crash) -> requeued by the reaper

    user_id, question_id, session_id and room_id point into other services'
    databases, so they are plain ids: a foreign key cannot cross databases.
    The guarantees those keys gave are kept by other means: the question is
    checked over HTTP at intake, and questions are never hard-deleted.
    """

    __tablename__ = "submissions"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    question_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    session_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    room_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    # Unique per user, so a retried POST returns the original submission. The
    # assessment service relies on this too: it finalises a test with keys
    # like "session:<id>:item:<id>", so a retried finalise never double-grades.
    idempotency_key: Mapped[str | None] = mapped_column(String(100))

    type: Mapped[QuestionType] = mapped_column(
        pg_enum(QuestionType, "question_type"), nullable=False
    )
    language: Mapped[str | None] = mapped_column(String(20))
    source_code: Mapped[str] = mapped_column(Text, default="", nullable=False)
    answer: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, nullable=False, server_default="{}"
    )
    # A "run" executes sample cases only and is not graded or rated.
    is_dry_run: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default=text("false")
    )

    status: Mapped[SubmissionStatus] = mapped_column(
        pg_enum(SubmissionStatus, "submission_status"),
        default=SubmissionStatus.QUEUED,
        nullable=False,
    )
    attempt: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    worker_id: Mapped[str | None] = mapped_column(String(120))

    enqueued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    queue_wait_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    execution_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    peak_memory_kb: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)

    score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    max_score: Mapped[float] = mapped_column(Float, default=100.0, nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    cases_passed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cases_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    compile_output: Mapped[str] = mapped_column(Text, default="", nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)

    # A copy of the AI service's review, written when its ai.review_completed
    # event arrives. Stored here so GET /submissions/{id} needs no extra call.
    ai_review: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    results: Mapped[list[SubmissionResult]] = relationship(
        back_populates="submission",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="SubmissionResult.ordinal",
    )

    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="user_idempotency"),
        CheckConstraint("score >= 0 AND score <= max_score", name="score_in_range"),
        CheckConstraint("cases_passed <= cases_total", name="cases_consistent"),
        CheckConstraint("attempt >= 0", name="attempt_non_negative"),
        Index("ix_submissions_user_recent", "user_id", "created_at"),
        Index("ix_submissions_question_recent", "question_id", "created_at"),
        Index("ix_submissions_session", "session_id", "created_at"),
        # The grader's claim query and the reaper both scan only in-flight rows.
        Index(
            "ix_submissions_inflight",
            "started_at",
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )


class SubmissionResult(Base, UUIDPrimaryKeyMixin):
    """Per-test-case outcome."""

    __tablename__ = "submission_results"

    submission_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False
    )
    # A test case in the question service: a plain id, no foreign key.
    test_case_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)

    outcome: Mapped[TestCaseOutcome] = mapped_column(
        pg_enum(TestCaseOutcome, "test_case_outcome"), nullable=False
    )
    execution_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    memory_kb: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    exit_code: Mapped[int | None] = mapped_column(Integer)

    # Only ever persisted for sample cases; hidden-case output would leak the
    # answer key through the API.
    stdout: Mapped[str] = mapped_column(Text, default="", nullable=False)
    stderr: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_visible: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default=text("false")
    )

    submission: Mapped[Submission] = relationship(back_populates="results")

    __table_args__ = (
        UniqueConstraint("submission_id", "ordinal", name="submission_ordinal"),
        Index("ix_submission_results_case_outcome", "test_case_id", "outcome"),
    )


class OutboxEvent(Base, OutboxEventMixin):
    __tablename__ = "outbox_events"


class ProcessedEvent(Base, ProcessedEventMixin):
    __tablename__ = "processed_events"
