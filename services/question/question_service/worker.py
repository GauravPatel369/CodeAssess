"""Question worker: keeps the replicated rating columns current.

    python -m question_service.worker

The rating service owns question ratings. This service keeps a copy because
the browser sorts by it and the adaptive picker orders by it.
"""

from __future__ import annotations

from sqlalchemy import update
from sqlalchemy.orm import Session

from codeassess_common.events import Event, EventType, QuestionRatingUpdated
from codeassess_common.worker import ServiceWorker
from question_service.db import db
from question_service.models import ProcessedEvent, Question


def on_question_rating_updated(session: Session, event: Event) -> None:
    data = QuestionRatingUpdated.model_validate(event.data)
    # attempt_count only grows, so it doubles as a version: an update carrying
    # fewer attempts than we already hold is older and is dropped.
    session.execute(
        update(Question)
        .where(Question.id == data.question_id, Question.attempt_count <= data.attempt_count)
        .values(
            rating=data.rating,
            attempt_count=data.attempt_count,
            pass_count=data.pass_count,
        )
    )


def build_worker() -> ServiceWorker:
    return ServiceWorker(
        name="question-worker",
        db=db,
        handlers={EventType.RATING_QUESTION_UPDATED: on_question_rating_updated},
        inbox_model=ProcessedEvent,
    )


if __name__ == "__main__":
    build_worker().run()
