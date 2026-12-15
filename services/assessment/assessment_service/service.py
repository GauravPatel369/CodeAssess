"""Timed, proctored practice tests.

The rule that governs this module: **the server owns the clock**. Every write
is checked against `ends_at` on the row, never against a duration the client
sends.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from assessment_service.clients import question_client, rating_client, submission_client
from assessment_service.config import settings
from assessment_service.finalise import finalise_async
from assessment_service.models import SessionItem, TestSession, Violation
from assessment_service.schemas import (
    DraftSave,
    SessionCreate,
    SessionDetail,
    SessionItemOut,
    SessionResult,
    SessionSummary,
    ViolationOut,
)
from codeassess_common.auth import AuthUser
from codeassess_common.enums import SessionStatus, ViolationAction, ViolationKind
from codeassess_common.http import UpstreamError
from codeassess_common.logging import get_logger
from codeassess_common.schemas import Page

log = get_logger(__name__)

DEFAULT_RATING = 1200.0


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"code": "session_not_found", "message": "No such session"},
    )


def _closed(session: TestSession) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "session_closed",
            "message": f"This session is {session.status.value} and can no longer be changed",
        },
    )


async def load(db: AsyncSession, user: AuthUser, session_id: uuid.UUID) -> TestSession:
    # Items load eagerly (lazy="selectin" on the relationship); a session has
    # at most 25, so there is nothing worth saving by skipping them.
    session = await db.get(TestSession, session_id)
    # 404 rather than 403 for someone else's session: 403 confirms the id.
    if session is None or session.user_id != user.id:
        raise _not_found()
    return session


def _expire_if_due(session: TestSession) -> bool:
    """Close a session whose deadline has passed (checked on every read too)."""
    if session.status is not SessionStatus.ACTIVE:
        return False
    if datetime.now(UTC) < session.ends_at:
        return False
    session.status = SessionStatus.AUTO_SUBMITTED
    session.submitted_at = session.ends_at
    return True


def _seconds_remaining(session: TestSession) -> int:
    if session.status is not SessionStatus.ACTIVE:
        return 0
    return max(0, int((session.ends_at - datetime.now(UTC)).total_seconds()))


async def _pick_questions(user: AuthUser, payload: SessionCreate) -> list[dict[str, Any]]:
    """Ask the question service for a question set.

    Adaptive tests target the user's rating, which lives in the rating
    service. If that service is down the test still starts, at the default
    rating: a slightly less tailored test beats no test.
    """
    body: dict[str, Any] = {
        "topics": payload.topics,
        "question_types": [t.value for t in payload.question_types],
        "difficulty": payload.difficulty.value if payload.difficulty else None,
        "count": payload.question_count,
    }
    if payload.adaptive:
        rating, solved = DEFAULT_RATING, []
        try:
            profile = await rating_client.get(f"/internal/users/{user.id}/profile")
            rating, solved = profile["rating"], profile["solved_question_ids"]
        except UpstreamError as exc:
            log.warning("session.rating_unavailable", error=str(exc))
        # Slightly above their rating: where learning is fastest.
        body["target_rating"] = rating + 50.0
        body["exclude_ids"] = solved
    return await question_client.post("/internal/questions/pick", json=body)


async def start_session(db: AsyncSession, user: AuthUser, payload: SessionCreate) -> SessionDetail:
    """Create a session and lock in its question set."""
    existing = (
        await db.execute(
            select(TestSession.id).where(
                TestSession.user_id == user.id,
                TestSession.status == SessionStatus.ACTIVE,
                TestSession.ends_at > datetime.now(UTC),
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "session_already_active",
                "message": "Finish or abandon your current test first",
                "field": str(existing),
            },
        )

    questions = await _pick_questions(user, payload)
    if not questions:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "no_questions_available",
                "message": "No questions match those filters",
            },
        )

    now = datetime.now(UTC)
    session = TestSession(
        user_id=user.id,
        topics=payload.topics,
        question_types=[t.value for t in payload.question_types],
        target_difficulty=payload.difficulty,
        is_adaptive=payload.adaptive,
        duration_seconds=payload.duration_minutes * 60,
        starts_at=now,
        ends_at=now + timedelta(minutes=payload.duration_minutes),
        max_score=100.0 * len(questions),
    )
    for ordinal, q in enumerate(questions):
        first_language = (q.get("allowed_languages") or [None])[0]
        session.items.append(
            SessionItem(
                question_id=q["id"],
                ordinal=ordinal,
                question_type=q["type"],
                topic=q["topic"],
                question_snapshot=q,
                draft_language=first_language,
                draft_code=(q.get("starter_code") or {}).get(first_language or "", ""),
            )
        )

    db.add(session)
    await db.flush()
    log.info(
        "session.started",
        session_id=str(session.id),
        questions=len(questions),
        adaptive=payload.adaptive,
    )
    return _to_detail(session)


def _to_detail(session: TestSession) -> SessionDetail:
    detail = SessionDetail.model_validate(session)
    detail.seconds_remaining = _seconds_remaining(session)
    items: list[SessionItemOut] = []
    for item in sorted(session.items, key=lambda i: i.ordinal):
        out = SessionItemOut.model_validate(item)
        out.question = item.question_snapshot or None
        items.append(out)
    detail.items = items
    return detail


async def _close(session: TestSession) -> None:
    """Try to finalise now. If the submission service is down, the sweep retries."""
    await finalise_async(session, submission_client)


async def get_session(db: AsyncSession, user: AuthUser, session_id: uuid.UUID) -> SessionDetail:
    session = await load(db, user, session_id)
    if _expire_if_due(session):
        await _close(session)
    return _to_detail(session)


async def save_draft(
    db: AsyncSession,
    user: AuthUser,
    session_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: DraftSave,
) -> None:
    """Autosave. Deliberately cheap and deliberately not a submission."""
    session = await load(db, user, session_id)
    if _expire_if_due(session):
        await _close(session)
    if session.status is not SessionStatus.ACTIVE:
        raise _closed(session)

    item = next((i for i in session.items if i.id == item_id), None)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "item_not_found", "message": "No such question in this session"},
        )
    if payload.language is not None:
        item.draft_language = payload.language
    item.draft_code = payload.code
    item.draft_answer = payload.answer
    item.last_saved_at = datetime.now(UTC)


async def record_violation(
    db: AsyncSession,
    user: AuthUser,
    session_id: uuid.UUID,
    kind: ViolationKind,
    detail: dict,
    request_id: str | None = None,
) -> ViolationOut:
    """Log a proctoring event and act on it if the count is high enough.

    Client-reported, so a determined cheat can suppress them: this raises the
    cost of casual cheating. The audit trail is append-only.
    """
    session = await load(db, user, session_id)
    if session.status is not SessionStatus.ACTIVE:
        raise _closed(session)

    session.violation_count += 1
    action = (
        ViolationAction.AUTO_SUBMITTED
        if session.violation_count >= settings.violation_limit
        else ViolationAction.WARNED
    )
    record = Violation(
        session_id=session.id,
        user_id=user.id,
        kind=kind,
        action=action,
        running_count=session.violation_count,
        detail=detail,
        request_id=request_id,
    )
    db.add(record)

    if action is ViolationAction.AUTO_SUBMITTED:
        session.status = SessionStatus.AUTO_SUBMITTED
        session.submitted_at = datetime.now(UTC)
        await _close(session)
        log.warning("session.auto_submitted", session_id=str(session.id), kind=kind.value)

    await db.flush()
    return ViolationOut.model_validate(record)


async def submit_session(db: AsyncSession, user: AuthUser, session_id: uuid.UUID) -> SessionResult:
    """Finish a session; every drafted answer becomes a submission."""
    session = await load(db, user, session_id)
    _expire_if_due(session)
    if session.status not in (SessionStatus.ACTIVE, SessionStatus.AUTO_SUBMITTED):
        raise _closed(session)
    if session.status is SessionStatus.ACTIVE:
        session.status = SessionStatus.SUBMITTED
        session.submitted_at = datetime.now(UTC)

    await _close(session)
    return build_result(session)


def build_result(session: TestSession) -> SessionResult:
    """Score a session from its own items.

    In the monolith this joined the submissions table. Now each item's score
    is written by the submission.graded consumer, so the result is computed
    from this service's data alone: a live view that fills in as grades land.
    """
    attempted = [i for i in session.items if i.final_submission_id or i.grade_status]
    per_topic: dict[str, dict[str, float]] = {}
    total = 0.0
    for item in attempted:
        bucket = per_topic.setdefault(item.topic, {"score": 0.0, "max": 0.0, "count": 0.0})
        bucket["score"] += item.score
        bucket["max"] += item.max_score
        bucket["count"] += 1
        total += item.score

    for bucket in per_topic.values():
        bucket["percentage"] = round(
            100.0 * bucket["score"] / bucket["max"] if bucket["max"] else 0.0, 1
        )

    session.total_score = round(total, 2)
    max_score = session.max_score or 1.0
    weakest = sorted(
        (t for t, b in per_topic.items() if b["count"]),
        key=lambda t: per_topic[t]["percentage"],
    )[:3]

    return SessionResult(
        session_id=session.id,
        status=session.status,
        total_score=session.total_score,
        max_score=session.max_score,
        percentage=round(100.0 * total / max_score, 1),
        questions_attempted=len(attempted),
        questions_total=len(session.items),
        violation_count=session.violation_count,
        per_topic=per_topic,
        weakest_topics=weakest,
    )


async def list_sessions(
    db: AsyncSession, user: AuthUser, *, limit: int = 20, offset: int = 0
) -> Page[SessionSummary]:
    rows = (
        (
            await db.execute(
                select(TestSession)
                .where(TestSession.user_id == user.id)
                .order_by(TestSession.created_at.desc())
                .limit(limit + 1)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return Page[SessionSummary](
        items=[SessionSummary.model_validate(s) for s in rows[:limit]],
        limit=limit,
        offset=offset,
        has_more=len(rows) > limit,
    )
