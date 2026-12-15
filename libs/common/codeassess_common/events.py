"""Event envelope and the event contracts between services.

Every event on the bus has the same envelope, and its ``data`` matches one of
the payload models below. The payload models are the contract: a producer
validates against them before writing to its outbox, and a consumer validates
again on receipt, so a malformed event is caught at both ends.

Routing keys are the event types, e.g. ``submission.graded``, on one durable
topic exchange. Each consuming service has its own queue bound to the keys it
cares about, so adding a consumer never touches the producer.
"""

from __future__ import annotations

import enum
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from codeassess_common.enums import Difficulty, QuestionType


class EventType(enum.StrEnum):
    # submission-service -> rating, ai, assessment
    SUBMISSION_GRADED = "submission.graded"
    # submission-service -> assessment
    SUBMISSION_FAILED = "submission.failed"
    # rating-service -> auth (replicated user rating)
    RATING_USER_UPDATED = "rating.user_updated"
    # rating-service -> question (replicated question rating and stats)
    RATING_QUESTION_UPDATED = "rating.question_updated"
    # ai-service -> submission (replicated review document)
    AI_REVIEW_COMPLETED = "ai.review_completed"


class Event(BaseModel):
    """The envelope. ``id`` is what consumers deduplicate on."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    type: str
    version: int = 1
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    producer: str
    # The request id that caused this event, so logs join up across services.
    correlation_id: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


# ------------------------------------------------------------- payloads ---


class SubmissionGraded(BaseModel):
    """A non-practice submission finished grading.

    Carries what consumers need so they do not have to call back: topic and
    difficulty for Elo, session id for test scoring, type for the AI reviewer.
    Source code is NOT included (it can be 200 KB); the AI service fetches it.
    """

    submission_id: uuid.UUID
    user_id: uuid.UUID
    question_id: uuid.UUID
    question_type: QuestionType
    topic: str
    difficulty: Difficulty
    session_id: uuid.UUID | None = None
    room_id: uuid.UUID | None = None
    language: str | None = None
    score: float
    max_score: float
    passed: bool
    cases_passed: int
    cases_total: int


class SubmissionFailed(BaseModel):
    submission_id: uuid.UUID
    user_id: uuid.UUID
    question_id: uuid.UUID
    session_id: uuid.UUID | None = None
    reason: str = ""


class UserRatingUpdated(BaseModel):
    user_id: uuid.UUID
    rating: float
    # Monotonic per user. Consumers ignore an update older than what they
    # hold, because the bus does not promise ordering between messages.
    version: int


class QuestionRatingUpdated(BaseModel):
    question_id: uuid.UUID
    rating: float
    attempt_count: int
    pass_count: int


class AIReviewCompleted(BaseModel):
    submission_id: uuid.UUID
    user_id: uuid.UUID | None = None
    review: dict[str, Any]


PAYLOADS: dict[str, type[BaseModel]] = {
    EventType.SUBMISSION_GRADED: SubmissionGraded,
    EventType.SUBMISSION_FAILED: SubmissionFailed,
    EventType.RATING_USER_UPDATED: UserRatingUpdated,
    EventType.RATING_QUESTION_UPDATED: QuestionRatingUpdated,
    EventType.AI_REVIEW_COMPLETED: AIReviewCompleted,
}


def parse_payload(event: Event) -> BaseModel:
    """Validate an event's data against its contract."""
    model = PAYLOADS.get(event.type)
    if model is None:
        raise ValueError(f"unknown event type {event.type!r}")
    return model.model_validate(event.data)
