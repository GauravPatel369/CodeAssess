"""Rating worker.

    python -m rating_service.worker

Consumes submission.graded, applies Elo, and relays the resulting
rating.user_updated / rating.question_updated events.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from codeassess_common.events import Event, EventType, SubmissionGraded
from codeassess_common.worker import ServiceWorker
from rating_service.db import db
from rating_service.elo import apply_result
from rating_service.models import OutboxEvent, ProcessedEvent


def on_submission_graded(session: Session, event: Event) -> None:
    apply_result(session, SubmissionGraded.model_validate(event.data))


def build_worker() -> ServiceWorker:
    return ServiceWorker(
        name="rating-worker",
        db=db,
        handlers={EventType.SUBMISSION_GRADED: on_submission_graded},
        inbox_model=ProcessedEvent,
        outbox_model=OutboxEvent,
    )


if __name__ == "__main__":
    build_worker().run()
