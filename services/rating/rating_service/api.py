from __future__ import annotations

import uuid

from fastapi import APIRouter
from sqlalchemy import select

from codeassess_common.auth import CurrentUser, InternalOnly
from rating_service.db import DbSession
from rating_service.models import DEFAULT_RATING, SolvedQuestion, TopicMastery, UserRating
from rating_service.schemas import MyRating, TopicOut, UserProfile

router = APIRouter(prefix="/ratings", tags=["ratings"])


@router.get("/me", response_model=MyRating, summary="My rating and per-topic mastery")
async def my_rating(user: CurrentUser, db: DbSession) -> MyRating:
    row = await db.get(UserRating, user.id)
    topics = (
        (
            await db.execute(
                select(TopicMastery)
                .where(TopicMastery.user_id == user.id)
                .order_by(TopicMastery.rating.desc())
            )
        )
        .scalars()
        .all()
    )
    return MyRating(
        rating=row.rating if row else DEFAULT_RATING,
        attempts=row.attempts if row else 0,
        topics=[TopicOut.model_validate(t) for t in topics],
    )


internal = APIRouter(prefix="/internal/users", tags=["internal"], dependencies=[InternalOnly])


@internal.get("/{user_id}/profile", response_model=UserProfile)
async def profile(user_id: uuid.UUID, db: DbSession) -> UserProfile:
    row = await db.get(UserRating, user_id)
    solved = (
        (
            await db.execute(
                select(SolvedQuestion.question_id).where(SolvedQuestion.user_id == user_id)
            )
        )
        .scalars()
        .all()
    )
    return UserProfile(
        user_id=user_id,
        rating=row.rating if row else DEFAULT_RATING,
        solved_question_ids=list(solved),
    )
