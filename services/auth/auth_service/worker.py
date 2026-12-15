"""Auth worker: keeps the replicated rating column current.

python -m auth_service.worker
"""

from __future__ import annotations

from sqlalchemy import update
from sqlalchemy.orm import Session

from auth_service.db import db
from auth_service.models import ProcessedEvent, User
from codeassess_common.events import Event, EventType, UserRatingUpdated
from codeassess_common.worker import ServiceWorker


def on_user_rating_updated(session: Session, event: Event) -> None:
    data = UserRatingUpdated.model_validate(event.data)
    # Only move forward. Two updates can arrive in either order; the version
    # check makes the older one a no-op instead of overwriting the newer.
    session.execute(
        update(User)
        .where(User.id == data.user_id, User.rating_version < data.version)
        .values(rating=data.rating, rating_version=data.version)
    )


def build_worker() -> ServiceWorker:
    return ServiceWorker(
        name="auth-worker",
        db=db,
        handlers={EventType.RATING_USER_UPDATED: on_user_rating_updated},
        inbox_model=ProcessedEvent,
    )


if __name__ == "__main__":
    build_worker().run()
