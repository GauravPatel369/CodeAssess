"""Submission events worker.

    python -m submission_service.worker

Three jobs, none of which may block grading, which is why they are not in the
grader process:

* relay the outbox (``submission.graded`` / ``submission.failed``) to RabbitMQ
* consume ``ai.review_completed`` and store the review on the submission
* reap submissions orphaned by a grader that died mid-run
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from codeassess_common.enums import SubmissionStatus
from codeassess_common.events import AIReviewCompleted, Event, EventType
from codeassess_common.logging import get_logger
from codeassess_common.worker import ServiceWorker, Sweep
from submission_service.config import settings
from submission_service.db import db
from submission_service.grader import fail_submission
from submission_service.models import OutboxEvent, ProcessedEvent, Submission

log = get_logger(__name__)

SWEEP_LOCK_KEY = 0x5B_0001


def on_review_completed(session: Session, event: Event) -> None:
    data = AIReviewCompleted.model_validate(event.data)
    session.execute(
        update(Submission).where(Submission.id == data.submission_id).values(ai_review=data.review)
    )


def reap_stuck_submissions() -> dict[str, int]:
    """Requeue submissions whose grader died mid-evaluation.

    A grader that is OOM-killed, or whose host disappears, leaves its row in
    RUNNING forever. This is the backstop.
    """
    cutoff = datetime.now(UTC) - timedelta(seconds=settings.reaper_after_seconds)
    requeued = abandoned = 0
    with db.sync_scope() as session:
        stuck = (
            session.execute(
                select(Submission)
                .where(
                    Submission.status == SubmissionStatus.RUNNING,
                    Submission.started_at < cutoff,
                )
                .with_for_update(skip_locked=True)
            )
            .scalars()
            .all()
        )
        for sub in stuck:
            if sub.attempt >= settings.submission_max_attempts:
                fail_submission(session, sub, "Abandoned: exceeded retry budget after worker loss")
                abandoned += 1
            else:
                sub.status = SubmissionStatus.QUEUED
                sub.worker_id = None
                sub.started_at = None
                requeued += 1
    if requeued or abandoned:
        log.warning("submissions.reaped", requeued=requeued, abandoned=abandoned)
    return {"requeued": requeued, "abandoned": abandoned}


def build_worker() -> ServiceWorker:
    return ServiceWorker(
        name="submission-worker",
        db=db,
        handlers={EventType.AI_REVIEW_COMPLETED: on_review_completed},
        inbox_model=ProcessedEvent,
        outbox_model=OutboxEvent,
        sweeps=[Sweep("reap_stuck_submissions", reap_stuck_submissions, 60.0)],
        sweep_lock_key=SWEEP_LOCK_KEY,
    )


if __name__ == "__main__":
    build_worker().run()
