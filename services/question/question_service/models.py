"""Question service schema."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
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
from codeassess_common.enums import Difficulty, QuestionType
from codeassess_common.outbox import ProcessedEventMixin


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = TYPE_ANNOTATION_MAP


class Question(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "questions"

    slug: Mapped[str] = mapped_column(String(140), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    constraints_md: Mapped[str] = mapped_column(Text, default="", nullable=False)

    type: Mapped[QuestionType] = mapped_column(
        pg_enum(QuestionType, "question_type"), nullable=False
    )
    difficulty: Mapped[Difficulty] = mapped_column(
        pg_enum(Difficulty, "difficulty"), nullable=False
    )
    topic: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    tags: Mapped[list[str]] = mapped_column(
        ARRAY(String(40)), default=list, nullable=False, server_default="{}"
    )

    # A READ-ONLY COPY of the rating service's numbers, kept current from its
    # rating.question_updated events. Stored here because the question browser
    # sorts and displays them, and the adaptive picker orders by rating; a
    # call to another service per listing row would be absurd.
    rating: Mapped[float] = mapped_column(Float, default=1200.0, nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    pass_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    time_limit_ms: Mapped[int] = mapped_column(Integer, default=5000, nullable=False)
    memory_limit_mb: Mapped[int] = mapped_column(Integer, default=256, nullable=False)
    allowed_languages: Mapped[list[str]] = mapped_column(
        ARRAY(String(20)), default=list, nullable=False, server_default="{}"
    )
    starter_code: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, nullable=False, server_default="{}"
    )
    reference_solution: Mapped[str | None] = mapped_column(Text)
    # Per-type payload, including the answer key for MCQ and SQL.
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, nullable=False, server_default="{}"
    )

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_ai_generated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Belongs to the auth service, so a plain id rather than a foreign key:
    # no constraint can span two databases.
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    test_cases: Mapped[list[TestCase]] = relationship(
        back_populates="question",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="TestCase.ordinal",
    )

    __table_args__ = (
        CheckConstraint("pass_count <= attempt_count", name="pass_le_attempt"),
        CheckConstraint("time_limit_ms BETWEEN 100 AND 60000", name="time_limit_range"),
        CheckConstraint("memory_limit_mb BETWEEN 16 AND 2048", name="memory_limit_range"),
        Index(
            "ix_questions_selector",
            "type",
            "difficulty",
            "rating",
            postgresql_where=text("is_active"),
        ),
        Index(
            "ix_questions_topic_active", "topic", "difficulty", postgresql_where=text("is_active")
        ),
        Index("ix_questions_tags", "tags", postgresql_using="gin"),
        Index(
            "ix_questions_fts",
            text("to_tsvector('english', title || ' ' || prompt)"),
            postgresql_using="gin",
        ),
    )


class TestCase(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One input/expected-output pair. Hidden ones are the answer key."""

    __tablename__ = "test_cases"

    question_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("questions.id", ondelete="CASCADE"), nullable=False
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    stdin: Mapped[str] = mapped_column(Text, default="", nullable=False)
    expected_stdout: Mapped[str] = mapped_column(Text, nullable=False)
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    weight: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, default="", nullable=False)

    question: Mapped[Question] = relationship(back_populates="test_cases")

    __table_args__ = (
        UniqueConstraint("question_id", "ordinal", name="question_ordinal"),
        CheckConstraint("weight > 0", name="weight_positive"),
        Index("ix_test_cases_sample", "question_id", postgresql_where=text("is_sample")),
    )


class ProcessedEvent(Base, ProcessedEventMixin):
    __tablename__ = "processed_events"
