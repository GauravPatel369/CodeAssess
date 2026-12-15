"""The answer key never appears in a public response."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from question_service.models import Question, TestCase
from question_service.schemas import QuestionFull
from question_service.service import to_detail

from codeassess_common.enums import Difficulty, QuestionType


def make_question(qtype: QuestionType, payload: dict) -> Question:
    q = Question(
        id=uuid.uuid4(),
        slug="q",
        title="Q",
        prompt="P",
        constraints_md="",
        type=qtype,
        difficulty=Difficulty.EASY,
        topic="t",
        tags=[],
        rating=1200.0,
        attempt_count=0,
        pass_count=0,
        time_limit_ms=5000,
        memory_limit_mb=256,
        allowed_languages=["python"],
        starter_code={},
        payload=payload,
        is_active=True,
        created_at=datetime.now(UTC),
    )
    q.test_cases = [
        TestCase(
            id=uuid.uuid4(),
            ordinal=0,
            stdin="1",
            expected_stdout="1",
            is_sample=True,
            weight=1.0,
            explanation="",
        ),
        TestCase(
            id=uuid.uuid4(),
            ordinal=1,
            stdin="SECRET-IN",
            expected_stdout="SECRET-OUT",
            is_sample=False,
            weight=1.0,
            explanation="",
        ),
    ]
    return q


def test_hidden_test_cases_are_not_public() -> None:
    detail = to_detail(make_question(QuestionType.CODE, {}))
    assert len(detail.sample_test_cases) == 1
    assert "SECRET" not in detail.model_dump_json()


def test_mcq_correct_answers_are_not_public() -> None:
    payload = {"choices": [{"key": "a"}, {"key": "b"}], "correct": ["b"]}
    detail = to_detail(make_question(QuestionType.MCQ, payload))
    assert "correct" not in detail.public_payload
    assert detail.public_payload["multiple"] is False


def test_sql_expected_rows_are_not_public() -> None:
    payload = {"schema_sql": "create table t(x int)", "expected_rows": [["SECRET"]]}
    detail = to_detail(make_question(QuestionType.SQL, payload))
    assert "expected_rows" not in detail.public_payload
    assert "SECRET" not in detail.model_dump_json()


def test_the_internal_view_does_carry_the_key() -> None:
    """The grader needs it. This shape exists only on /internal routes."""
    full = QuestionFull.model_validate(make_question(QuestionType.CODE, {}))
    assert any(tc.expected_stdout == "SECRET-OUT" for tc in full.test_cases)
