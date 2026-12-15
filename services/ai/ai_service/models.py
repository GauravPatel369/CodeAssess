"""AI service schema."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import CheckConstraint, Float, Index, Integer, MetaData, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from codeassess_common.db import (
    NAMING_CONVENTION,
    TYPE_ANNOTATION_MAP,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    pg_enum,
)
from codeassess_common.enums import AIPurpose
from codeassess_common.outbox import OutboxEventMixin, ProcessedEventMixin


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = TYPE_ANNOTATION_MAP


class AIInteraction(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Audit + cost ledger for every LLM call.

    1. Per-user daily budgets are enforced by counting rows here.
    2. Output that becomes user-visible feedback must be reproducible.
    3. Prompt/response pairs are the dataset for evaluating a prompt change.

    The four ids point into other services, so they are plain columns.
    """

    __tablename__ = "ai_interactions"

    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    submission_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    session_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    room_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    purpose: Mapped[AIPurpose] = mapped_column(pg_enum(AIPurpose, "ai_purpose"), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False)

    prompt_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    prompt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    response: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, nullable=False, server_default="{}"
    )

    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    ok: Mapped[bool] = mapped_column(default=True, nullable=False, server_default=text("true"))
    error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    cached: Mapped[bool] = mapped_column(
        default=False, nullable=False, server_default=text("false")
    )

    __table_args__ = (
        CheckConstraint(
            "prompt_tokens >= 0 AND completion_tokens >= 0", name="tokens_non_negative"
        ),
        Index(
            "ix_ai_interactions_budget",
            "user_id",
            "created_at",
            postgresql_where=text("NOT cached AND ok"),
        ),
        Index("ix_ai_interactions_submission", "submission_id"),
        Index("ix_ai_interactions_purpose_time", "purpose", "created_at"),
    )


class OutboxEvent(Base, OutboxEventMixin):
    __tablename__ = "outbox_events"


class ProcessedEvent(Base, ProcessedEventMixin):
    __tablename__ = "processed_events"
