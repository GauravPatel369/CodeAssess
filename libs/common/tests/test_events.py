"""The event contracts between services.

A malformed event must be stopped at the producer (before it is written to the
outbox) and again at the consumer, never discovered by a handler halfway
through changing data.
"""

from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from codeassess_common.events import PAYLOADS, Event, EventType, parse_payload
from codeassess_common.outbox import add_event


class FakeSession:
    def __init__(self) -> None:
        self.added: list = []

    def add(self, row) -> None:
        self.added.append(row)


class FakeOutbox:
    def __init__(self, **kw) -> None:
        self.__dict__.update(kw)


def graded(**override) -> dict:
    data = {
        "submission_id": str(uuid.uuid4()),
        "user_id": str(uuid.uuid4()),
        "question_id": str(uuid.uuid4()),
        "question_type": "code",
        "topic": "arrays",
        "difficulty": "easy",
        "score": 80.0,
        "max_score": 100.0,
        "passed": False,
        "cases_passed": 4,
        "cases_total": 5,
    }
    data.update(override)
    return data


def test_every_event_type_has_a_contract() -> None:
    assert set(PAYLOADS) == set(EventType)


def test_the_producer_refuses_an_invalid_payload() -> None:
    with pytest.raises(ValidationError):
        add_event(FakeSession(), FakeOutbox, EventType.SUBMISSION_GRADED, graded(score="lots"))


def test_the_outbox_row_holds_the_full_envelope() -> None:
    session = FakeSession()
    event = add_event(session, FakeOutbox, EventType.SUBMISSION_GRADED, graded())
    (row,) = session.added
    assert row.id == event.id
    assert row.event_type == "submission.graded"
    # What the relay publishes is exactly what was staged.
    assert Event.model_validate(row.payload) == event


def test_the_consumer_validates_against_the_same_contract() -> None:
    event = Event(type=EventType.SUBMISSION_GRADED, producer="test", data=graded())
    assert parse_payload(event).cases_total == 5

    broken = Event(type=EventType.SUBMISSION_GRADED, producer="test", data={"score": 1})
    with pytest.raises(ValidationError):
        parse_payload(broken)


def test_an_unknown_event_type_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown event type"):
        parse_payload(Event(type="mystery.happened", producer="test"))


def test_every_event_gets_a_unique_id_for_deduplication() -> None:
    session = FakeSession()
    a = add_event(session, FakeOutbox, EventType.SUBMISSION_GRADED, graded())
    b = add_event(session, FakeOutbox, EventType.SUBMISSION_GRADED, graded())
    assert a.id != b.id
