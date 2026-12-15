"""Question catalogue.

The rule that governs this whole module: **the answer key never leaves the
service on a public route**. Hidden test cases, MCQ correct answers and SQL
expected rows all live on the Question row, and every public read path strips
them: `to_detail()` is the only way a question reaches a public response model.

`get_full()` is the one exception, and it is served only on /internal, which the
gateway refuses. The submission service needs the answer key to grade.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import Select, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from codeassess_common.auth import AuthUser
from codeassess_common.enums import Difficulty, QuestionType
from codeassess_common.schemas import Page
from question_service.models import Question, TestCase
from question_service.schemas import (
    PickRequest,
    QuestionCreate,
    QuestionDetail,
    QuestionFull,
    QuestionSummary,
    QuestionUpdate,
    TestCaseOut,
)


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"code": "question_not_found", "message": "No such question"},
    )


def _public_payload(question: Question) -> dict[str, Any]:
    """Strip the answer key from a question's type-specific payload.

    Allow-list, not deny-list. A deny-list means a new payload field is exposed
    by default, and the first time that happens it is an answer leak.
    """
    payload = question.payload or {}

    if question.type is QuestionType.MCQ:
        return {
            "choices": payload.get("choices", []),
            "multiple": len(payload.get("correct", [])) > 1,
        }
    if question.type is QuestionType.SQL:
        return {
            "schema_sql": payload.get("schema_sql", ""),
            "sample_rows": payload.get("sample_rows", []),
            "dialect": "sqlite",
        }
    if question.type in (QuestionType.SYSTEM_DESIGN, QuestionType.BEHAVIORAL):
        # Criteria names help the candidate; weights would let them game it.
        rubric = payload.get("rubric", [])
        return {"rubric_criteria": [c.get("criterion") for c in rubric if isinstance(c, dict)]}
    return {}


def to_detail(question: Question) -> QuestionDetail:
    """The only sanctioned way to serialise a question for a candidate."""
    detail = QuestionDetail.model_validate(question)
    detail.sample_test_cases = [
        TestCaseOut.model_validate(tc) for tc in question.test_cases if tc.is_sample
    ]
    detail.public_payload = _public_payload(question)
    return detail


def _visible(stmt: Select, user: AuthUser) -> Select:
    """Non-admins only ever see active questions."""
    if user.is_admin:
        return stmt
    return stmt.where(Question.is_active.is_(True))


async def list_questions(
    db: AsyncSession,
    user: AuthUser,
    *,
    topic: str | None = None,
    question_type: QuestionType | None = None,
    difficulty: Difficulty | None = None,
    search: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> Page[QuestionSummary]:
    stmt = _visible(select(Question), user)

    if topic:
        stmt = stmt.where(Question.topic == topic)
    if question_type:
        stmt = stmt.where(Question.type == question_type)
    if difficulty:
        stmt = stmt.where(Question.difficulty == difficulty)
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(or_(Question.title.ilike(term), Question.topic.ilike(term)))

    # Fetch one extra row instead of running COUNT(*): whether a next page
    # exists is all the UI needs.
    rows = (
        (
            await db.execute(
                stmt.order_by(Question.difficulty, Question.title).limit(limit + 1).offset(offset)
            )
        )
        .scalars()
        .all()
    )

    return Page[QuestionSummary](
        items=[QuestionSummary.model_validate(q) for q in rows[:limit]],
        limit=limit,
        offset=offset,
        has_more=len(rows) > limit,
    )


async def get_question(db: AsyncSession, user: AuthUser, question_id: uuid.UUID) -> QuestionDetail:
    stmt = _visible(
        select(Question)
        .where(Question.id == question_id)
        .options(selectinload(Question.test_cases)),
        user,
    )
    question = (await db.execute(stmt)).scalar_one_or_none()
    if question is None:
        raise _not_found()
    return to_detail(question)


async def list_topics(db: AsyncSession) -> list[dict[str, Any]]:
    """Topics with question counts, for the browser's filter sidebar."""
    rows = (
        await db.execute(
            select(Question.topic, func.count(Question.id))
            .where(Question.is_active.is_(True))
            .group_by(Question.topic)
            .order_by(Question.topic)
        )
    ).all()
    return [{"topic": topic, "count": count} for topic, count in rows]


async def create_question(
    db: AsyncSession, author: AuthUser, payload: QuestionCreate
) -> QuestionDetail:
    question = Question(
        slug=payload.slug,
        title=payload.title,
        prompt=payload.prompt,
        constraints_md=payload.constraints_md,
        type=payload.type,
        difficulty=payload.difficulty,
        topic=payload.topic,
        tags=payload.tags,
        time_limit_ms=payload.time_limit_ms,
        memory_limit_mb=payload.memory_limit_mb,
        allowed_languages=payload.allowed_languages,
        starter_code=payload.starter_code,
        reference_solution=payload.reference_solution,
        payload=payload.payload,
        created_by_id=author.id,
    )
    for ordinal, case in enumerate(payload.test_cases):
        question.test_cases.append(
            TestCase(
                ordinal=ordinal,
                stdin=case.stdin,
                expected_stdout=case.expected_stdout,
                is_sample=case.is_sample,
                weight=case.weight,
                explanation=case.explanation,
            )
        )

    db.add(question)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "slug_taken",
                "message": f"A question with slug {payload.slug!r} already exists",
                "field": "slug",
            },
        ) from exc

    await db.refresh(question, ["test_cases"])
    return to_detail(question)


async def update_question(
    db: AsyncSession, question_id: uuid.UUID, payload: QuestionUpdate
) -> QuestionDetail:
    question = (
        await db.execute(
            select(Question)
            .where(Question.id == question_id)
            .options(selectinload(Question.test_cases))
        )
    ).scalar_one_or_none()
    if question is None:
        raise _not_found()

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(question, field, value)

    await db.flush()
    return to_detail(question)


async def archive_question(db: AsyncSession, question_id: uuid.UUID) -> None:
    """Soft delete.

    Never a hard delete: submissions in another service still point at this
    id, and no foreign key exists to stop a delete from orphaning them, so the
    rule is enforced here instead.
    """
    question = await db.get(Question, question_id)
    if question is None:
        raise _not_found()
    question.is_active = False
    await db.flush()


# ------------------------------------------------------------------ internal ---


async def get_full(db: AsyncSession, question_id: uuid.UUID) -> QuestionFull:
    """The question including its answer key. Internal callers only."""
    question = (
        await db.execute(
            select(Question)
            .where(Question.id == question_id)
            .options(selectinload(Question.test_cases))
        )
    ).scalar_one_or_none()
    if question is None:
        raise _not_found()
    return QuestionFull.model_validate(question)


async def get_details(db: AsyncSession, ids: list[uuid.UUID]) -> list[QuestionDetail]:
    """Public views of several questions in one call (answer key stripped).

    The assessment service uses this to render a test, instead of one HTTP
    call per question.
    """
    if not ids:
        return []
    rows = (
        (
            await db.execute(
                select(Question)
                .where(Question.id.in_(ids))
                .options(selectinload(Question.test_cases))
            )
        )
        .scalars()
        .all()
    )
    return [to_detail(q) for q in rows]


async def pick(db: AsyncSession, req: PickRequest) -> list[QuestionDetail]:
    """Choose questions for a new test, returned answer-key-stripped.

    Returns the public detail, not just ids, because the assessment service
    snapshots it into the test: the question set is locked in at start, and a
    test in progress then never depends on this service being up.

    Adaptive (target_rating set): the questions rated nearest the target,
    skipping ones the user already solved, backfilling with solved ones rather
    than returning a short test. Otherwise a random sample of the filters.
    """

    def _filtered() -> Select:
        stmt = (
            select(Question)
            .where(Question.is_active.is_(True))
            .options(selectinload(Question.test_cases))
        )
        if req.topics:
            stmt = stmt.where(Question.topic.in_(req.topics))
        if req.question_types:
            stmt = stmt.where(Question.type.in_(req.question_types))
        if req.difficulty and req.target_rating is None:
            stmt = stmt.where(Question.difficulty == req.difficulty)
        return stmt

    if req.target_rating is None:
        # Random order so retaking the same filters does not serve the same test.
        stmt = _filtered().order_by(func.random()).limit(req.count)
        rows = list((await db.execute(stmt)).scalars().all())
        return [to_detail(q) for q in rows]

    distance = func.abs(Question.rating - req.target_rating)
    stmt = _filtered()
    if req.exclude_ids:
        stmt = stmt.where(Question.id.not_in(req.exclude_ids))
    rows = list((await db.execute(stmt.order_by(distance).limit(req.count))).scalars().all())

    # Fall back to solved questions rather than an empty test, which would
    # look like a broken feature to the candidate.
    if len(rows) < req.count:
        extra = (await db.execute(_filtered().order_by(distance).limit(req.count))).scalars().all()
        seen = {q.id for q in rows}
        rows += [q for q in extra if q.id not in seen]

    return [to_detail(q) for q in rows[: req.count]]
