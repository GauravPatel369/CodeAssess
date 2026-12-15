"""Transactional outbox (producer side) and inbox (consumer side).

Why an outbox: a service must change its own data AND tell other services, and
those are two systems -- its database and the broker. Writing to both is the
dual-write problem, and it is exactly how the monolith once lost work: the row
committed, the enqueue went to a broker that was not there, and nothing ever
ran (docs/14-bugs-found.md #8).

So a service never publishes directly. It inserts the event into its own
``outbox_events`` table *in the same transaction* as the change. Either both
commit or neither does. A relay then reads unpublished rows and publishes them,
marking each one only after the broker confirms it.

Why an inbox: the relay can publish an event, crash before marking it, and
publish it again. Delivery is at-least-once, so every consumer must be
idempotent. ``processed_events`` records each event id in the same transaction
as the consumer's effect; a duplicate hits the primary key and is skipped.
At-least-once delivery plus an idempotent consumer is the honest version of
"exactly once".
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Protocol

from pydantic import BaseModel
from sqlalchemy import DateTime, Index, Integer, String, func, select, text
from sqlalchemy.dialects.postgresql import JSONB, UUID, insert
from sqlalchemy.orm import Mapped, Session, declared_attr, mapped_column

from codeassess_common.config import get_settings
from codeassess_common.events import PAYLOADS, Event
from codeassess_common.logging import get_logger, request_id_ctx

log = get_logger(__name__)


class OutboxEventMixin:
    """Columns for a service's ``outbox_events`` table."""

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    # The full envelope, exactly as it will be published.
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    publish_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    @declared_attr.directive
    def __table_args__(cls) -> tuple[Any, ...]:  # noqa: N805
        # The relay scans only unpublished rows. Partial, so the index stays
        # tiny however long the table's history grows.
        return (
            Index(
                f"ix_{cls.__tablename__}_unpublished",  # type: ignore[attr-defined]
                "created_at",
                postgresql_where=text("published_at IS NULL"),
            ),
        )


class ProcessedEventMixin:
    """Columns for a service's ``processed_events`` (inbox) table."""

    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


# --------------------------------------------------------------- producer ---


def add_event(
    db: Any,
    model: type[OutboxEventMixin],
    event_type: str,
    data: BaseModel | dict[str, Any],
) -> Event:
    """Stage an event in the caller's transaction.

    Works with a sync ``Session`` or an ``AsyncSession`` (``add`` is sync on
    both). Nothing is published until the transaction commits and the relay
    picks the row up, which is the whole point.
    """
    contract = PAYLOADS.get(event_type)
    if isinstance(data, BaseModel):
        body = data.model_dump(mode="json")
    elif contract is not None:
        body = contract.model_validate(data).model_dump(mode="json")
    else:
        body = data

    event = Event(
        type=event_type,
        producer=get_settings().service_name,
        correlation_id=request_id_ctx.get(),
        data=body,
    )
    db.add(model(id=event.id, event_type=event.type, payload=event.model_dump(mode="json")))  # type: ignore[call-arg]
    return event


class Publisher(Protocol):
    def publish(self, routing_key: str, body: dict[str, Any]) -> None: ...


def relay_outbox(
    db: Session, model: type[OutboxEventMixin], publisher: Publisher, *, batch: int = 100
) -> int:
    """Publish pending outbox rows. Returns how many were published.

    ``SKIP LOCKED`` lets several relays run at once without sending the same
    row twice in the normal case. If publishing fails partway, the exception
    rolls the transaction back: rows already sent stay unmarked and go out
    again next time, which the consumers' inbox absorbs.
    """
    rows = (
        db.execute(
            select(model)
            .where(model.published_at.is_(None))
            .order_by(model.created_at)
            .limit(batch)
            .with_for_update(skip_locked=True)
        )
        .scalars()
        .all()
    )
    now = datetime.now(UTC)
    for row in rows:
        row.publish_attempts += 1
        publisher.publish(row.event_type, row.payload)
        row.published_at = now
    if rows:
        log.info("outbox.published", count=len(rows))
    return len(rows)


# --------------------------------------------------------------- consumer ---


def claim_event(db: Session, model: type[ProcessedEventMixin], event: Event) -> bool:
    """Record that this event is being processed. False if already done.

    The insert is the lock: a concurrent duplicate blocks on the same primary
    key until this transaction ends, then conflicts and is skipped.
    """
    claimed = db.execute(
        insert(model)
        .values(event_id=event.id, event_type=event.type)
        .on_conflict_do_nothing(index_elements=["event_id"])
        .returning(model.event_id)
    ).scalar_one_or_none()
    return claimed is not None


Handler = Callable[[Session, Event], None]
