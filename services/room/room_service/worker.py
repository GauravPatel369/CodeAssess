"""Room worker: closes rooms nobody has touched in a while.

    python -m room_service.worker

Sweep only. The room service neither publishes nor consumes events, so this
worker never connects to the broker.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from codeassess_common.enums import RoomStatus
from codeassess_common.worker import ServiceWorker, Sweep
from room_service.config import settings
from room_service.db import db
from room_service.models import InterviewRoom

SWEEP_LOCK_KEY = 0x50_0001


def close_idle_rooms() -> dict[str, int]:
    cutoff = datetime.now(UTC) - timedelta(seconds=settings.room_idle_timeout_seconds)
    with db.sync_scope() as session:
        closed = session.execute(
            update(InterviewRoom)
            .where(
                InterviewRoom.status != RoomStatus.ENDED, InterviewRoom.last_activity_at < cutoff
            )
            .values(status=RoomStatus.ENDED, ended_at=datetime.now(UTC))
            .returning(InterviewRoom.id)
        ).all()
    return {"closed": len(closed)}


def build_worker() -> ServiceWorker:
    return ServiceWorker(
        name="room-worker",
        db=db,
        sweeps=[Sweep("close_idle_rooms", close_idle_rooms, 120.0)],
        sweep_lock_key=SWEEP_LOCK_KEY,
    )


if __name__ == "__main__":
    build_worker().run()
