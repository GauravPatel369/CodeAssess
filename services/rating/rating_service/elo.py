"""Elo rating, applied when a graded submission arrives.

Treats "user attempts question" as a match between two rated players. Both
ratings move by the surprise in the result, so question difficulty
self-corrects from evidence instead of depending on the author's label.
See docs/adr/0010-elo-for-adaptive-difficulty.md.

The maths is unchanged from the monolith. What changed is where the inputs
come from (the event, not a join) and where the outputs go (this service's
tables plus two outbox events, not the users and questions tables).
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from codeassess_common.events import (
    EventType,
    QuestionRatingUpdated,
    SubmissionGraded,
    UserRatingUpdated,
)
from codeassess_common.logging import get_logger
from codeassess_common.outbox import add_event
from rating_service.models import (
    DEFAULT_RATING,
    OutboxEvent,
    QuestionRating,
    SolvedQuestion,
    TopicMastery,
    UserRating,
)

log = get_logger(__name__)

# K controls how far a rating moves per result.
# Users start volatile so a new account converges quickly, then settle.
K_USER_NEW = 32.0
K_USER_ESTABLISHED = 16.0
ESTABLISHED_AFTER_ATTEMPTS = 30
# Questions move far more slowly: one result should barely shift them.
K_QUESTION = 8.0


def expected_score(player_rating: float, opponent_rating: float) -> float:
    """Standard Elo expectation: probability the player "wins"."""
    return 1.0 / (1.0 + 10.0 ** ((opponent_rating - player_rating) / 400.0))


def k_factor(attempts: int) -> float:
    return K_USER_NEW if attempts < ESTABLISHED_AFTER_ATTEMPTS else K_USER_ESTABLISHED


def _lock_or_create(session: Session, model: type, key: str, value: object) -> object:
    """Fetch a row FOR UPDATE, creating it with defaults first if missing.

    The insert-if-absent makes creation race-free; the lock then serialises
    two results for the same user (or question) arriving at once.
    """
    session.execute(insert(model).values({key: value}).on_conflict_do_nothing())
    return session.execute(
        select(model).where(getattr(model, key) == value).with_for_update()
    ).scalar_one()


def apply_result(session: Session, result: SubmissionGraded) -> dict[str, float]:
    """Update user, question and topic ratings, and stage the update events."""
    # Fixed lock order (user, then question), so two concurrent results can
    # never deadlock on each other's rows.
    user: UserRating = _lock_or_create(session, UserRating, "user_id", result.user_id)  # type: ignore[assignment]
    question: QuestionRating = _lock_or_create(  # type: ignore[assignment]
        session, QuestionRating, "question_id", result.question_id
    )

    # Fractional score, not binary pass/fail: passing 8 of 10 cases is real
    # evidence about ability.
    actual = max(0.0, min(1.0, result.score / result.max_score)) if result.max_score else 0.0
    expected = expected_score(user.rating, question.rating)
    surprise = actual - expected

    mastery = session.execute(
        select(TopicMastery).where(
            TopicMastery.user_id == result.user_id, TopicMastery.topic == result.topic
        )
    ).scalar_one_or_none()
    k_user = k_factor(mastery.attempts if mastery else 0)

    user.rating = round(max(0.0, user.rating + k_user * surprise), 2)
    user.attempts += 1
    user.version += 1
    question.rating = round(max(0.0, question.rating - K_QUESTION * surprise), 2)
    question.attempt_count += 1
    if result.passed:
        question.pass_count += 1
        session.execute(
            insert(SolvedQuestion)
            .values(user_id=result.user_id, question_id=result.question_id)
            .on_conflict_do_nothing()
        )

    # Upsert: two results for the same topic would otherwise race on the
    # unique (user_id, topic) index.
    now = datetime.now(UTC)
    topic_expected = expected_score(mastery.rating if mastery else DEFAULT_RATING, question.rating)
    topic_delta = k_user * (actual - topic_expected)
    session.execute(
        insert(TopicMastery)
        .values(
            user_id=result.user_id,
            topic=result.topic,
            rating=round(DEFAULT_RATING + topic_delta, 2),
            attempts=1,
            passes=1 if result.passed else 0,
            last_difficulty=result.difficulty,
            last_attempted_at=now,
        )
        .on_conflict_do_update(
            index_elements=[TopicMastery.user_id, TopicMastery.topic],
            set_={
                "rating": TopicMastery.rating + topic_delta,
                "attempts": TopicMastery.attempts + 1,
                "passes": TopicMastery.passes + (1 if result.passed else 0),
                "last_difficulty": result.difficulty,
                "last_attempted_at": now,
            },
        )
    )

    # Same transaction as the ratings: the announcements cannot be lost, and
    # cannot go out for a change that rolled back.
    add_event(
        session,
        OutboxEvent,
        EventType.RATING_USER_UPDATED,
        UserRatingUpdated(user_id=result.user_id, rating=user.rating, version=user.version),
    )
    add_event(
        session,
        OutboxEvent,
        EventType.RATING_QUESTION_UPDATED,
        QuestionRatingUpdated(
            question_id=result.question_id,
            rating=question.rating,
            attempt_count=question.attempt_count,
            pass_count=question.pass_count,
        ),
    )

    log.info(
        "rating.updated",
        user_id=str(result.user_id),
        question_id=str(result.question_id),
        expected=round(expected, 3),
        actual=round(actual, 3),
        user_rating=user.rating,
        question_rating=question.rating,
    )
    return {"user_rating": user.rating, "question_rating": question.rating}
