"""Assessment worker.

    python -m assessment_service.worker

* consumes submission.graded / submission.failed and writes each score onto
  the matching session item
* sweeps: closes sessions past their deadline, and retries finalising any
  closed session whose answers have not all reached the submission service
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from assessment_service.clients import submission_client
from assessment_service.db import db
from assessment_service.finalise import finalise_sync
from assessment_service.models import ProcessedEvent, SessionItem, TestSession
from codeassess_common.enums import SessionStatus
from codeassess_common.events import Event, EventType, SubmissionFailed, SubmissionGraded
from codeassess_common.logging import get_logger
from codeassess_common.worker import ServiceWorker, Sweep

log = get_logger(__name__)

SWEEP_LOCK_KEY = 0x5E_0001
FINALISE_BATCH = 20


def on_submission_graded(session: Session, event: Event) -> None:
    data = SubmissionGraded.model_validate(event.data)
    if data.session_id is None:
        return  # practice or room submission: not part of a test
    # Matched on (session, question), unique per session, rather than on the
    # submission id: the event can arrive before the finalise call that
    # created the submission has committed its id here.
    session.execute(
        update(SessionItem)
        .where(
            SessionItem.session_id == data.session_id, SessionItem.question_id == data.question_id
        )
        .values(
            final_submission_id=data.submission_id,
            grade_status="graded",
            graded_at=datetime.now(UTC),
            score=data.score,
            max_score=data.max_score,
        )
    )


def on_submission_failed(session: Session, event: Event) -> None:
    data = SubmissionFailed.model_validate(event.data)
    if data.session_id is None:
        return
    session.execute(
        update(SessionItem)
        .where(
            SessionItem.session_id == data.session_id, SessionItem.question_id == data.question_id
        )
        .values(
            final_submission_id=data.submission_id,
            grade_status="failed",
            graded_at=datetime.now(UTC),
            score=0.0,
        )
    )


def expire_sessions() -> dict[str, int]:
    """Close timed sessions past their deadline. The server owns the clock."""
    now = datetime.now(UTC)
    with db.sync_scope() as session:
        expired = session.execute(
            update(TestSession)
            .where(TestSession.status == SessionStatus.ACTIVE, TestSession.ends_at < now)
            .values(status=SessionStatus.AUTO_SUBMITTED, submitted_at=TestSession.ends_at)
            .returning(TestSession.id)
        ).all()
    return {"expired": len(expired)}


def finalise_pending_sessions() -> dict[str, int]:
    """Retry handing drafted answers to the submission service.

    Covers sessions the expiry sweep just closed (nobody was there to submit
    them) and sessions whose finalise call failed during the request.
    """
    done = pending = 0
    with db.sync_scope() as session:
        rows = (
            session.execute(
                select(TestSession)
                .where(
                    TestSession.status != SessionStatus.ACTIVE,
                    TestSession.finalised_at.is_(None),
                )
                .order_by(TestSession.submitted_at)
                .limit(FINALISE_BATCH)
                .with_for_update(skip_locked=True)
            )
            .scalars()
            .all()
        )
        for test in rows:
            if finalise_sync(test, submission_client):
                done += 1
            else:
                pending += 1
    if pending:
        log.warning("sessions.finalise_pending", pending=pending)
    return {"finalised": done, "pending": pending}


def build_worker() -> ServiceWorker:
    return ServiceWorker(
        name="assessment-worker",
        db=db,
        handlers={
            EventType.SUBMISSION_GRADED: on_submission_graded,
            EventType.SUBMISSION_FAILED: on_submission_failed,
        },
        inbox_model=ProcessedEvent,
        sweeps=[
            Sweep("expire_sessions", expire_sessions, 30.0),
            Sweep("finalise_pending_sessions", finalise_pending_sessions, 15.0),
        ],
        sweep_lock_key=SWEEP_LOCK_KEY,
    )


if __name__ == "__main__":
    build_worker().run()
