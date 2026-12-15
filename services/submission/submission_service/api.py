from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from codeassess_common.auth import CurrentUser, InternalOnly, get_idempotency_key
from codeassess_common.schemas import Page
from submission_service import service
from submission_service.db import DbSession
from submission_service.schemas import (
    InternalSubmissionCreate,
    SubmissionAccepted,
    SubmissionCreate,
    SubmissionDetail,
    SubmissionInternal,
    SubmissionSummary,
)

router = APIRouter(prefix="/submissions", tags=["submissions"])


@router.post(
    "",
    response_model=SubmissionAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit a solution",
    description=(
        "Returns immediately with 202. Grading happens in the grader process; "
        "poll `poll_url` for the result. Send an `Idempotency-Key` header to "
        "make retries safe."
    ),
)
async def create_submission(
    payload: SubmissionCreate,
    user: CurrentUser,
    db: DbSession,
    idempotency_key: Annotated[str | None, Depends(get_idempotency_key)] = None,
) -> SubmissionAccepted:
    return await service.create_submission(db, user.id, payload, idempotency_key=idempotency_key)


@router.get("", response_model=Page[SubmissionSummary], summary="My submissions")
async def list_submissions(
    user: CurrentUser,
    db: DbSession,
    question_id: uuid.UUID | None = None,
    session_id: uuid.UUID | None = None,
    include_dry_runs: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[SubmissionSummary]:
    return await service.list_submissions(
        db,
        user.id,
        question_id=question_id,
        session_id=session_id,
        include_dry_runs=include_dry_runs,
        limit=limit,
        offset=offset,
    )


@router.get("/languages", summary="Supported execution languages")
async def languages(user: CurrentUser) -> dict[str, list[str]]:
    return {"languages": await service.supported_languages()}


@router.get("/{submission_id}", response_model=SubmissionDetail, summary="Submission detail")
async def get_submission(
    submission_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> SubmissionDetail:
    return await service.get_submission(db, user.id, user.is_admin, submission_id)


# POST /submissions/hint now lives in the AI service. The gateway routes that
# exact path there, so the public URL the frontend calls did not change.


# --------------------------------------------------------------- internal API ---

internal = APIRouter(prefix="/internal/submissions", tags=["internal"], dependencies=[InternalOnly])


@internal.post("", response_model=SubmissionAccepted, status_code=status.HTTP_202_ACCEPTED)
async def internal_create(payload: InternalSubmissionCreate, db: DbSession) -> SubmissionAccepted:
    return await service.create_submission(
        db,
        payload.user_id,
        SubmissionCreate.model_validate(payload.model_dump(exclude={"user_id", "idempotency_key"})),
        idempotency_key=payload.idempotency_key,
    )


@internal.get("/{submission_id}", response_model=SubmissionInternal)
async def internal_get(submission_id: uuid.UUID, db: DbSession) -> SubmissionInternal:
    return await service.get_internal(db, submission_id)
