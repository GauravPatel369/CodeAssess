"""Submission intake and reads.

The job here is deliberately small: validate, persist, return 202. Grading
happens in the grader process. What changed from the monolith is validation:
the question lives in another service now, so it is fetched over HTTP, and the
supported languages come from the execution service.
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from codeassess_common.enums import QuestionType, SubmissionStatus
from codeassess_common.logging import get_logger
from codeassess_common.schemas import Page
from submission_service.clients import execution_client, question_client
from submission_service.config import settings
from submission_service.models import Submission
from submission_service.schemas import (
    ResultOut,
    SubmissionAccepted,
    SubmissionCreate,
    SubmissionDetail,
    SubmissionInternal,
    SubmissionSummary,
)

log = get_logger(__name__)

# The language list changes only when the execution service is redeployed, so
# it is cached rather than fetched on every submission.
_LANGUAGES_TTL_SECONDS = 60.0
_languages_cache: tuple[float, list[str]] | None = None


async def supported_languages() -> list[str]:
    global _languages_cache
    now = time.monotonic()
    if _languages_cache and now - _languages_cache[0] < _LANGUAGES_TTL_SECONDS:
        return _languages_cache[1]
    body = await execution_client.get("/internal/languages")
    languages = list(body["languages"])
    _languages_cache = (now, languages)
    return languages


def _bad_request(code: str, message: str, field: str | None = None) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"code": code, "message": message, "field": field},
    )


def _not_found(what: str = "submission") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"code": f"{what}_not_found", "message": f"No such {what}"},
    )


async def _by_key(db: AsyncSession, user_id: uuid.UUID, key: str) -> Submission | None:
    return (
        await db.execute(
            select(Submission).where(
                Submission.user_id == user_id, Submission.idempotency_key == key
            )
        )
    ).scalar_one_or_none()


async def create_submission(
    db: AsyncSession,
    user_id: uuid.UUID,
    payload: SubmissionCreate,
    *,
    idempotency_key: str | None = None,
) -> SubmissionAccepted:
    # Idempotency first, so a retried POST is cheap. The unique index is the
    # real guarantee; the IntegrityError branch below closes the race.
    if idempotency_key:
        existing = await _by_key(db, user_id, idempotency_key)
        if existing is not None:
            return _accepted(existing, deduplicated=True)

    # The full question, hidden cases included, because a dry run needs to
    # know whether sample cases exist. None means 404 from the question service.
    question: dict[str, Any] | None = await question_client.get(
        f"/internal/questions/{payload.question_id}", allow_404=True
    )
    if question is None or not question["is_active"]:
        raise _not_found("question")

    qtype = QuestionType(question["type"])

    if qtype is QuestionType.CODE:
        if not payload.language:
            raise _bad_request("language_required", "Select a language", "language")
        language = payload.language.lower()
        languages = await supported_languages()
        if language not in languages:
            raise _bad_request(
                "unsupported_language",
                f"Supported languages: {', '.join(languages)}",
                "language",
            )
        allowed = question.get("allowed_languages") or []
        if allowed and language not in allowed:
            raise _bad_request(
                "language_not_allowed",
                f"This question accepts: {', '.join(allowed)}",
                "language",
            )
        if not payload.source_code.strip():
            raise _bad_request("empty_submission", "Write some code first", "source_code")

    if qtype is QuestionType.MCQ and not payload.answer.get("selected"):
        raise _bad_request("no_answer_selected", "Select an answer", "answer")

    # A dry run with no sample cases would execute nothing and report a
    # meaningless pass, so refuse it explicitly.
    if (
        payload.is_dry_run
        and qtype is QuestionType.CODE
        and not any(tc["is_sample"] for tc in question.get("test_cases", []))
    ):
        raise _bad_request("no_sample_cases", "This question has no sample tests to run")

    submission = Submission(
        user_id=user_id,
        question_id=payload.question_id,
        session_id=payload.session_id,
        room_id=payload.room_id,
        idempotency_key=idempotency_key,
        type=qtype,
        language=(payload.language or "").lower() or None,
        source_code=payload.source_code,
        answer=payload.answer,
        is_dry_run=payload.is_dry_run,
        status=SubmissionStatus.QUEUED,
        enqueued_at=datetime.now(UTC),
    )
    db.add(submission)

    try:
        await db.flush()
    except IntegrityError:
        # Lost the idempotency race: a concurrent identical request won.
        await db.rollback()
        if idempotency_key:
            winner = await _by_key(db, user_id, idempotency_key)
            if winner is not None:
                return _accepted(winner, deduplicated=True)
        raise

    # No enqueue call: the QUEUED row IS the queue entry, written in the same
    # transaction as everything else.
    log.info(
        "submission.accepted",
        submission_id=str(submission.id),
        question_id=str(payload.question_id),
        type=qtype.value,
        dry_run=payload.is_dry_run,
    )
    return _accepted(submission)


def _accepted(submission: Submission, *, deduplicated: bool = False) -> SubmissionAccepted:
    sid = submission.id
    return SubmissionAccepted(
        id=sid,
        status=submission.status,
        poll_url=f"{settings.api_v1_prefix}/submissions/{sid}",
        websocket_url=f"/ws/submissions/{sid}",
        deduplicated=deduplicated,
    )


async def _load(db: AsyncSession, submission_id: uuid.UUID) -> Submission | None:
    return (
        await db.execute(
            select(Submission)
            .where(Submission.id == submission_id)
            .options(selectinload(Submission.results))
        )
    ).scalar_one_or_none()


def _detail(submission: Submission, model: type[SubmissionDetail] = SubmissionDetail) -> Any:
    detail = model.model_validate(submission)
    detail.results = [
        ResultOut.model_validate(r) for r in sorted(submission.results, key=lambda r: r.ordinal)
    ]
    return detail


async def get_submission(
    db: AsyncSession, user_id: uuid.UUID, is_admin: bool, submission_id: uuid.UUID
) -> SubmissionDetail:
    submission = await _load(db, submission_id)
    # 404, not 403, for someone else's: confirming the id exists leaks it.
    if submission is None or (submission.user_id != user_id and not is_admin):
        raise _not_found()
    return _detail(submission)


async def get_internal(db: AsyncSession, submission_id: uuid.UUID) -> SubmissionInternal:
    submission = await _load(db, submission_id)
    if submission is None:
        raise _not_found()
    return _detail(submission, SubmissionInternal)


async def list_submissions(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    question_id: uuid.UUID | None = None,
    session_id: uuid.UUID | None = None,
    include_dry_runs: bool = False,
    limit: int = 20,
    offset: int = 0,
) -> Page[SubmissionSummary]:
    stmt = select(Submission).where(Submission.user_id == user_id)

    if question_id:
        stmt = stmt.where(Submission.question_id == question_id)
    if session_id:
        stmt = stmt.where(Submission.session_id == session_id)
    if not include_dry_runs:
        stmt = stmt.where(Submission.is_dry_run.is_(False))

    rows = (
        (
            await db.execute(
                stmt.order_by(Submission.created_at.desc()).limit(limit + 1).offset(offset)
            )
        )
        .scalars()
        .all()
    )

    return Page[SubmissionSummary](
        items=[SubmissionSummary.model_validate(s) for s in rows[:limit]],
        limit=limit,
        offset=offset,
        has_more=len(rows) > limit,
    )
