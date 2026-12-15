from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from codeassess_common.auth import CurrentUser, InternalOnly, RequireAdmin
from codeassess_common.enums import Difficulty, QuestionType
from codeassess_common.schemas import Page
from question_service import service
from question_service.db import DbSession
from question_service.schemas import (
    DetailsRequest,
    PickRequest,
    QuestionCreate,
    QuestionDetail,
    QuestionFull,
    QuestionSummary,
    QuestionUpdate,
)

router = APIRouter(prefix="/questions", tags=["questions"])


@router.get("", response_model=Page[QuestionSummary], summary="Browse questions")
async def list_questions(
    user: CurrentUser,
    db: DbSession,
    topic: str | None = None,
    type: QuestionType | None = None,
    difficulty: Difficulty | None = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[QuestionSummary]:
    return await service.list_questions(
        db,
        user,
        topic=topic,
        question_type=type,
        difficulty=difficulty,
        search=search,
        limit=limit,
        offset=offset,
    )


@router.get("/topics", summary="Topics with question counts")
async def list_topics(user: CurrentUser, db: DbSession) -> list[dict[str, object]]:
    return await service.list_topics(db)


@router.get(
    "/{question_id}",
    response_model=QuestionDetail,
    summary="Question detail",
    description="Sample test cases only. The answer key is never in a public response.",
)
async def get_question(question_id: uuid.UUID, user: CurrentUser, db: DbSession) -> QuestionDetail:
    return await service.get_question(db, user, question_id)


@router.post(
    "",
    response_model=QuestionDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Create a question (admin)",
)
async def create_question(
    payload: QuestionCreate, admin: RequireAdmin, db: DbSession
) -> QuestionDetail:
    return await service.create_question(db, admin, payload)


@router.patch("/{question_id}", response_model=QuestionDetail, summary="Update a question (admin)")
async def update_question(
    question_id: uuid.UUID, payload: QuestionUpdate, admin: RequireAdmin, db: DbSession
) -> QuestionDetail:
    return await service.update_question(db, question_id, payload)


@router.delete(
    "/{question_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Archive a question (admin)",
)
async def archive_question(question_id: uuid.UUID, admin: RequireAdmin, db: DbSession) -> Response:
    await service.archive_question(db, question_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------- internal API ---
# Other services only. The gateway answers 404 for /internal/*, and every route
# here also checks the shared internal token.

internal = APIRouter(prefix="/internal/questions", tags=["internal"], dependencies=[InternalOnly])


@internal.get("/{question_id}", response_model=QuestionFull)
async def internal_get_full(question_id: uuid.UUID, db: DbSession) -> QuestionFull:
    return await service.get_full(db, question_id)


@internal.post("/details", response_model=list[QuestionDetail])
async def internal_details(req: DetailsRequest, db: DbSession) -> list[QuestionDetail]:
    return await service.get_details(db, req.ids)


@internal.post("/pick", response_model=list[QuestionDetail])
async def internal_pick(req: PickRequest, db: DbSession) -> list[QuestionDetail]:
    return await service.pick(db, req)
