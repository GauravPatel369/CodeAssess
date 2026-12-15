"""Hand a finished test's drafted answers to the submission service.

This is the part of the monolith that changed most. There, finalising was one
INSERT per draft into the shared submissions table, inside the same
transaction that closed the session. Now submissions belong to another
service, so each one is an HTTP call, and HTTP calls fail.

So finalising is written as a retryable, idempotent step (a small saga):

* each item is sent with the idempotency key ``session:<sid>:item:<iid>``, so a
  retry after a timeout returns the submission that was already created
  instead of grading the answer twice;
* an item whose call fails is simply left without a submission id, and the
  session keeps ``finalised_at = NULL``;
* the worker's ``finalise_pending_sessions`` sweep retries such sessions until
  every drafted answer has a submission.

The submission service refusing a draft (a 4xx, e.g. no language selected) is
not a failure to retry: the item is marked "rejected" and scores zero.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from assessment_service.models import SessionItem, TestSession
from codeassess_common.http import UpstreamError
from codeassess_common.logging import get_logger

log = get_logger(__name__)

PATH = "/internal/submissions"


def idempotency_key(session: TestSession, item: SessionItem) -> str:
    return f"session:{session.id}:item:{item.id}"


def submission_body(session: TestSession, item: SessionItem) -> dict[str, Any]:
    return {
        "user_id": str(session.user_id),
        "question_id": str(item.question_id),
        "session_id": str(session.id),
        "language": item.draft_language,
        "source_code": item.draft_code,
        "answer": item.draft_answer,
        "is_dry_run": False,
        "idempotency_key": idempotency_key(session, item),
    }


def pending_items(session: TestSession) -> list[SessionItem]:
    """Drafted answers that have not been handed over yet."""
    return [
        i
        for i in session.items
        if i.has_draft and i.final_submission_id is None and i.grade_status is None
    ]


def _apply(item: SessionItem, response: dict[str, Any] | None, error: UpstreamError | None) -> bool:
    """Record one call's outcome on the item. True if the item is settled."""
    if error is None and response is not None:
        item.final_submission_id = response["id"]
        return True
    if error is not None and error.is_client_error:
        item.grade_status = "rejected"
        item.graded_at = datetime.now(UTC)
        return True
    return False


async def finalise_async(session: TestSession, client: Any) -> bool:
    """Request-path variant. True when the session is fully finalised."""
    settled = True
    for item in pending_items(session):
        try:
            response = await client.post(PATH, json=submission_body(session, item))
            settled &= _apply(item, response, None)
        except UpstreamError as exc:
            log.warning("session.finalise_item_failed", item_id=str(item.id), error=str(exc))
            settled &= _apply(item, None, exc)
    if settled:
        session.finalised_at = datetime.now(UTC)
    return settled


def finalise_sync(session: TestSession, client: Any) -> bool:
    """Worker variant, same logic over the synchronous client."""
    settled = True
    for item in pending_items(session):
        try:
            response = client.post_sync(PATH, json=submission_body(session, item))
            settled &= _apply(item, response, None)
        except UpstreamError as exc:
            log.warning("session.finalise_item_failed", item_id=str(item.id), error=str(exc))
            settled &= _apply(item, None, exc)
    if settled:
        session.finalised_at = datetime.now(UTC)
    return settled
