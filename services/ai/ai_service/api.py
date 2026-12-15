"""Public AI routes.

Only one: the hint. Its public path stayed /api/v1/submissions/hint so the
frontend did not change; the gateway sends that exact path here and the rest
of /api/v1/submissions to the submission service.
"""

from __future__ import annotations

import uuid
from typing import Any

import anyio
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from ai_service.clients import question_client
from ai_service.db import db
from ai_service.review import generate_hint
from codeassess_common.auth import CurrentUser

router = APIRouter(prefix="/submissions", tags=["ai"])


class HintRequest(BaseModel):
    question_id: uuid.UUID
    language: str = "python"
    # What they have written so far. A hint for an empty editor is different
    # from one for a nearly-working attempt.
    attempt: str = Field(default="", max_length=50_000)


@router.post(
    "/hint",
    summary="Ask for a hint",
    description=(
        "Returns one nudge toward the idea the candidate is missing, never a "
        "solution. Counts against the daily AI budget. 503 means no hint is "
        "available right now, not that something broke."
    ),
)
async def get_hint(payload: HintRequest, user: CurrentUser) -> dict[str, Any]:
    question = await question_client.get(
        f"/internal/questions/{payload.question_id}", allow_404=True
    )
    if question is None or not question["is_active"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "question_not_found", "message": "No such question"},
        )

    def _run() -> dict[str, Any] | None:
        # The provider SDKs are synchronous, so the call runs on a worker
        # thread with its own short transaction for the ledger row.
        with db.sync_scope() as session:
            return generate_hint(
                session,
                question=question,
                attempt=payload.attempt,
                language=payload.language,
                user_id=user.id,
            )

    hint = await anyio.to_thread.run_sync(_run)
    if hint is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "ai_unavailable", "message": "No hint available right now"},
        )
    return hint
