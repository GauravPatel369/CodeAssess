"""AI worker: reviews graded code submissions.

    python -m ai_service.worker

Consumes submission.graded. For code questions it fetches the submission
(source code is not in the event: it can be 200 KB) and the question, asks the
model for a review, and publishes ai.review_completed through the outbox. The
submission service stores that review so the result page can show it.

If the model is down or over budget there is simply no review. Nothing is
retried and nothing fails: the grade was final before this ran.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from ai_service.clients import question_client, submission_client
from ai_service.config import settings
from ai_service.db import db
from ai_service.models import OutboxEvent, ProcessedEvent
from ai_service.review import review_submission
from codeassess_common.enums import QuestionType
from codeassess_common.events import AIReviewCompleted, Event, EventType, SubmissionGraded
from codeassess_common.outbox import add_event
from codeassess_common.worker import ServiceWorker


def on_submission_graded(session: Session, event: Event) -> None:
    graded = SubmissionGraded.model_validate(event.data)
    if not settings.ai_enabled:
        return
    # MCQ and SQL already carry an author-written explanation, which is better
    # than a generated one.
    if graded.question_type is not QuestionType.CODE:
        return

    # An upstream failure raises, the message is requeued, and the broker's
    # delivery limit stops it retrying forever.
    submission = submission_client.get_sync(
        f"/internal/submissions/{graded.submission_id}", allow_404=True
    )
    question = question_client.get_sync(f"/internal/questions/{graded.question_id}", allow_404=True)
    if submission is None or question is None or submission["status"] != "completed":
        return

    review = review_submission(session, submission, question)
    if review is None:
        return
    add_event(
        session,
        OutboxEvent,
        EventType.AI_REVIEW_COMPLETED,
        AIReviewCompleted(
            submission_id=graded.submission_id, user_id=graded.user_id, review=review
        ),
    )


def build_worker() -> ServiceWorker:
    return ServiceWorker(
        name="ai-worker",
        db=db,
        handlers={EventType.SUBMISSION_GRADED: on_submission_graded},
        inbox_model=ProcessedEvent,
        outbox_model=OutboxEvent,
    )


if __name__ == "__main__":
    build_worker().run()
