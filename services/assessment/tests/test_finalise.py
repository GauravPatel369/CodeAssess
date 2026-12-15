"""Finalising a test: the step that became a network call when the system
was split, and so had to become retryable and idempotent."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from assessment_service.finalise import finalise_sync, idempotency_key, pending_items
from assessment_service.models import SessionItem, TestSession

from codeassess_common.http import UpstreamError


def make_session(drafts: list[tuple[str, dict]]) -> TestSession:
    now = datetime.now(UTC)
    session = TestSession(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        duration_seconds=600,
        starts_at=now,
        ends_at=now + timedelta(minutes=10),
    )
    for ordinal, (code, answer) in enumerate(drafts):
        session.items.append(
            SessionItem(
                id=uuid.uuid4(),
                question_id=uuid.uuid4(),
                ordinal=ordinal,
                question_type="code",
                topic="arrays",
                draft_language="python",
                draft_code=code,
                draft_answer=answer,
            )
        )
    return session


class FakeSubmissionService:
    """Fails the calls it is told to, and remembers what it was sent."""

    def __init__(self, fail: dict[int, UpstreamError] | None = None) -> None:
        self.fail = fail or {}
        self.calls: list[dict] = []

    def post_sync(self, path: str, json: dict) -> dict:
        self.calls.append(json)
        error = self.fail.pop(len(self.calls) - 1, None)
        if error is not None:
            raise error
        return {"id": str(uuid.uuid4()), "status": "queued"}


def test_every_drafted_answer_becomes_a_submission() -> None:
    session = make_session([("print(1)", {}), ("", {"selected": ["b"]})])
    client = FakeSubmissionService()
    assert finalise_sync(session, client) is True
    assert session.finalised_at is not None
    assert all(item.final_submission_id for item in session.items)


def test_unattempted_questions_are_not_submitted() -> None:
    session = make_session([("print(1)", {}), ("   ", {})])
    client = FakeSubmissionService()
    finalise_sync(session, client)
    assert len(client.calls) == 1


def test_each_item_carries_a_stable_idempotency_key() -> None:
    """A retry after a timeout must return the same submission, not grade twice."""
    session = make_session([("print(1)", {})])
    client = FakeSubmissionService()
    finalise_sync(session, client)
    item = session.items[0]
    assert client.calls[0]["idempotency_key"] == f"session:{session.id}:item:{item.id}"
    assert idempotency_key(session, item) == client.calls[0]["idempotency_key"]


def test_an_outage_leaves_the_session_for_the_sweep_to_retry() -> None:
    session = make_session([("print(1)", {}), ("print(2)", {})])
    down = UpstreamError("submission-service", "unreachable")
    client = FakeSubmissionService(fail={1: down})

    assert finalise_sync(session, client) is False
    assert session.finalised_at is None
    assert [i.final_submission_id is not None for i in session.items] == [True, False]

    # The retry resends only what is still pending.
    assert finalise_sync(session, client) is True
    assert len(client.calls) == 3
    assert pending_items(session) == []


def test_a_refused_draft_is_settled_not_retried_forever() -> None:
    """A 4xx (e.g. no language chosen) will never succeed: score it zero."""
    session = make_session([("print(1)", {})])
    refused = UpstreamError("submission-service", "HTTP 400", status=400)
    client = FakeSubmissionService(fail={0: refused})
    assert finalise_sync(session, client) is True
    assert session.items[0].grade_status == "rejected"
