"""AI feedback: code review after a grade, hints on request.

The score was decided by the test cases before any of this runs; nothing here
can change it. In the monolith these functions read the submission and the
question with a join. Here they arrive as plain dicts fetched from the
submission and question services.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from ai_service.ai import AIRequest, complete_or_none
from ai_service.ai.prompts import (
    CODE_REVIEW_SCHEMA,
    CODE_REVIEW_SYSTEM,
    FOLLOW_UP_SCHEMA,
    FOLLOW_UP_SYSTEM,
    HINT_SCHEMA,
    HINT_SYSTEM,
    code_review_prompt,
    follow_up_prompt,
    hint_prompt,
)
from codeassess_common.enums import AIPurpose
from codeassess_common.logging import get_logger

log = get_logger(__name__)

# Truncated so one enormous submission cannot blow the context window or budget.
MAX_SOURCE_CHARS = 12_000


def review_submission(
    db: Session, submission: dict[str, Any], question: dict[str, Any]
) -> dict[str, Any] | None:
    """Generate feedback for one completed code submission, or None."""
    sid = uuid.UUID(str(submission["id"]))
    user_id = uuid.UUID(str(submission["user_id"]))
    language = submission.get("language") or "python"
    source = (submission.get("source_code") or "")[:MAX_SOURCE_CHARS]
    failing = sorted(
        {r["outcome"] for r in submission.get("results", []) if r["outcome"] != "passed"}
    )

    review = complete_or_none(
        db,
        AIRequest(
            prompt=code_review_prompt(
                title=question["title"],
                prompt_md=question["prompt"],
                language=language,
                source=source,
                passed=submission["passed"],
                cases_passed=submission["cases_passed"],
                cases_total=submission["cases_total"],
                failing_outcomes=failing,
            ),
            purpose=AIPurpose.CODE_REVIEW,
            system=CODE_REVIEW_SYSTEM,
            schema=CODE_REVIEW_SCHEMA,
            user_id=user_id,
            submission_id=sid,
        ),
    )
    if review is None:
        log.info("ai_review.unavailable", submission_id=str(sid))
        return None

    payload: dict[str, Any] = dict(review.data)

    # A follow-up question only makes sense once they have actually solved it.
    if submission["passed"]:
        follow_up = complete_or_none(
            db,
            AIRequest(
                prompt=follow_up_prompt(title=question["title"], language=language, source=source),
                purpose=AIPurpose.FOLLOW_UP,
                system=FOLLOW_UP_SYSTEM,
                schema=FOLLOW_UP_SCHEMA,
                user_id=user_id,
                submission_id=sid,
            ),
        )
        if follow_up is not None:
            payload["follow_up"] = follow_up.data

    log.info("ai_review.completed", submission_id=str(sid), cached=review.cached)
    return payload


def generate_hint(
    db: Session, *, question: dict[str, Any], attempt: str, language: str, user_id: uuid.UUID
) -> dict[str, Any] | None:
    """A nudge for someone who is stuck. Counts against their daily budget."""
    response = complete_or_none(
        db,
        AIRequest(
            prompt=hint_prompt(
                title=question["title"],
                prompt_md=question["prompt"],
                attempt=attempt[:MAX_SOURCE_CHARS],
                language=language,
            ),
            purpose=AIPurpose.HINT,
            system=HINT_SYSTEM,
            schema=HINT_SCHEMA,
            user_id=user_id,
        ),
    )
    return response.data if response else None
