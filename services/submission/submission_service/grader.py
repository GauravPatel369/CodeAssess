"""Grader process: claims queued submissions and grades them.

    python -m submission_service.grader

Run it as many times as you want capacity. ``FOR UPDATE SKIP LOCKED`` means
two graders never claim the same row, so scaling out needs no coordination.

What it does per submission:

1. claim     conditional UPDATE queued -> running (exactly-once claim)
2. fetch     the full question from the question service (answer key included)
3. evaluate  POST it to the execution service, which runs the sandbox
4. persist   results + ``submission.graded`` into the outbox, ONE transaction

Step 4 is the important change from the monolith. There, a grade was followed
by direct calls into the rating and AI code. Here the grader does not know who
cares about a grade: it records the fact, and the relay publishes it. If the
broker is down, grading carries on and the events wait in the outbox.

No database transaction is held open across steps 2-3, which take seconds:
that would pin a connection and hold row locks while untrusted code runs.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from codeassess_common.enums import SubmissionStatus
from codeassess_common.events import EventType, SubmissionFailed, SubmissionGraded
from codeassess_common.http import UpstreamError
from codeassess_common.logging import get_logger
from codeassess_common.outbox import add_event
from codeassess_common.worker import ServiceWorker
from submission_service.clients import execution_client, question_client
from submission_service.config import settings
from submission_service.db import db
from submission_service.models import OutboxEvent, Submission, SubmissionResult

log = get_logger(__name__)


def claim_next_submission(session: Session, worker_id: str) -> uuid.UUID | None:
    """Take ownership of one queued submission, or return None if idle."""
    candidate = session.execute(
        select(Submission.id)
        .where(Submission.status == SubmissionStatus.QUEUED)
        .order_by(Submission.enqueued_at.asc().nulls_last(), Submission.created_at.asc())
        .limit(1)
        .with_for_update(skip_locked=True)
    ).scalar_one_or_none()
    if candidate is None:
        return None

    # Conditional UPDATE: the row lock is released at commit, so this is what
    # keeps a claim exactly-once against a reaper requeue racing the same id.
    return session.execute(
        update(Submission)
        .where(Submission.id == candidate, Submission.status == SubmissionStatus.QUEUED)
        .values(
            status=SubmissionStatus.RUNNING,
            started_at=datetime.now(UTC),
            worker_id=worker_id,
            attempt=Submission.attempt + 1,
        )
        .returning(Submission.id)
    ).scalar_one_or_none()


def fail_submission(session: Session, submission: Submission, message: str) -> None:
    """Mark failed and, for a graded submission, tell the assessment service."""
    submission.status = SubmissionStatus.FAILED
    submission.finished_at = datetime.now(UTC)
    submission.error_message = message[:2000]
    if not submission.is_dry_run:
        add_event(
            session,
            OutboxEvent,
            EventType.SUBMISSION_FAILED,
            SubmissionFailed(
                submission_id=submission.id,
                user_id=submission.user_id,
                question_id=submission.question_id,
                session_id=submission.session_id,
                reason=message[:500],
            ),
        )


def _evaluation_request(sub: dict[str, Any], question: dict[str, Any]) -> dict[str, Any]:
    return {
        **sub,
        "question_type": question["type"],
        "payload": question.get("payload") or {},
        "test_cases": question.get("test_cases") or [],
        "time_limit_ms": question["time_limit_ms"],
        "memory_limit_mb": question["memory_limit_mb"],
    }


def grade(submission_id: uuid.UUID, worker_id: str) -> str:
    """Grade one claimed submission. Returns the outcome, for logs and tests."""
    # --- 1. verify the claim and read what we need -----------------------
    with db.sync_scope() as session:
        sub = session.get(Submission, submission_id)
        if sub is None or sub.status is not SubmissionStatus.RUNNING or sub.worker_id != worker_id:
            return "skipped"
        if sub.enqueued_at and sub.started_at:
            wait = (sub.started_at - sub.enqueued_at).total_seconds()
            sub.queue_wait_ms = max(0, int(wait * 1000))
        # Plain values, so nothing below touches a closed session.
        snapshot = {
            "submission_id": str(sub.id),
            "question_id": str(sub.question_id),
            "language": sub.language,
            "source_code": sub.source_code,
            "answer": sub.answer or {},
            "is_dry_run": sub.is_dry_run,
        }

    # --- 2 + 3. fetch the question and evaluate, no transaction open -----
    try:
        question = question_client.get_sync(
            f"/internal/questions/{snapshot['question_id']}", allow_404=True
        )
        if question is None:
            with db.sync_scope() as session:
                row = session.get(Submission, submission_id)
                if row is not None:
                    fail_submission(session, row, "Question no longer exists")
            return "failed"
        result = execution_client.post_sync(
            "/internal/evaluate", json=_evaluation_request(snapshot, question)
        )
    except UpstreamError as exc:
        if exc.is_client_error:
            # The execution service refused the request itself (for example
            # an unsupported question type). Retrying cannot help.
            with db.sync_scope() as session:
                row = session.get(Submission, submission_id)
                if row is not None:
                    fail_submission(session, row, str(exc))
            return "failed"
        # Infrastructure failure, not bad user code. Putting the row back in
        # QUEUED is the retry; `attempt`, bumped by the claim, bounds it.
        log.warning("grader.upstream_failed", submission_id=str(submission_id), error=str(exc))
        with db.sync_scope() as session:
            row = session.get(Submission, submission_id)
            if row is None:
                return "vanished"
            if row.attempt < settings.submission_max_attempts:
                row.status = SubmissionStatus.QUEUED
                row.worker_id = None
                row.started_at = None
                return "requeued"
            fail_submission(session, row, f"Evaluation failed after retries: {exc}")
        return "failed"

    # --- 4. persist the grade and its event, one transaction --------------
    with db.sync_scope() as session:
        row = session.get(Submission, submission_id)
        if row is None or row.status is not SubmissionStatus.RUNNING:
            return "vanished"

        row.status = SubmissionStatus.COMPLETED
        row.finished_at = datetime.now(UTC)
        row.score = result["score"]
        row.max_score = result["max_score"]
        row.passed = result["passed"]
        row.cases_passed = result["cases_passed"]
        row.cases_total = result["cases_total"]
        row.compile_output = result.get("compile_output", "")
        row.error_message = result.get("error_message", "")
        row.execution_ms = result.get("execution_ms", 0)
        row.peak_memory_kb = result.get("peak_memory_kb", 0)

        # Replace rather than append: a retry must not leave two generations
        # of results on one submission.
        session.execute(
            delete(SubmissionResult).where(SubmissionResult.submission_id == submission_id)
        )
        for case in result.get("cases", []):
            session.add(
                SubmissionResult(
                    submission_id=submission_id,
                    test_case_id=case.get("test_case_id"),
                    ordinal=case["ordinal"],
                    outcome=case["outcome"],
                    execution_ms=case.get("execution_ms", 0),
                    memory_kb=case.get("memory_kb", 0),
                    exit_code=case.get("exit_code"),
                    stdout=case.get("stdout", ""),
                    stderr=case.get("stderr", ""),
                    is_visible=case.get("is_visible", False),
                )
            )

        # Practice runs are not graded, so nobody downstream hears about them.
        if not row.is_dry_run:
            add_event(
                session,
                OutboxEvent,
                EventType.SUBMISSION_GRADED,
                SubmissionGraded(
                    submission_id=row.id,
                    user_id=row.user_id,
                    question_id=row.question_id,
                    question_type=question["type"],
                    topic=question["topic"],
                    difficulty=question["difficulty"],
                    session_id=row.session_id,
                    room_id=row.room_id,
                    language=row.language,
                    score=row.score,
                    max_score=row.max_score,
                    passed=row.passed,
                    cases_passed=row.cases_passed,
                    cases_total=row.cases_total,
                ),
            )

    log.info(
        "submission.completed",
        submission_id=str(submission_id),
        score=result["score"],
        passed=result["passed"],
        cases=f"{result['cases_passed']}/{result['cases_total']}",
    )
    return "completed"


def drain_one(worker_id: str) -> bool:
    """Claim and grade one submission. True if there was one."""
    with db.sync_scope() as session:
        claimed = claim_next_submission(session, worker_id)
    if claimed is None:
        return False
    try:
        grade(claimed, worker_id)
    except Exception as exc:
        # Unforeseen. Leave the row RUNNING; the reaper retries or abandons it.
        log.exception("grader.crashed", submission_id=str(claimed), error=str(exc))
    return True


def build_grader() -> ServiceWorker:
    # No handlers and no outbox: the grader never touches the broker, so a
    # broker outage cannot stop grading. The events worker relays the outbox.
    return ServiceWorker(name="submission-grader", db=db, loop_hook=drain_one)


if __name__ == "__main__":
    build_grader().run()
