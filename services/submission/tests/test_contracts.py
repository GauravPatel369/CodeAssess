"""What the submission service sends to, and accepts from, other services."""

from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError
from submission_service.grader import _evaluation_request
from submission_service.schemas import InternalSubmissionCreate, SubmissionCreate


def test_internal_create_converts_to_a_normal_submission() -> None:
    payload = InternalSubmissionCreate(
        user_id=uuid.uuid4(),
        question_id=uuid.uuid4(),
        source_code="print(1)",
        language="python",
        idempotency_key="session:a:item:b",
    )
    public = SubmissionCreate.model_validate(
        payload.model_dump(exclude={"user_id", "idempotency_key"})
    )
    assert public.source_code == "print(1)"


def test_an_empty_submission_is_refused_at_the_boundary() -> None:
    with pytest.raises(ValidationError):
        SubmissionCreate(question_id=uuid.uuid4())


def test_the_evaluation_request_has_every_field_execution_needs() -> None:
    snapshot = {
        "submission_id": str(uuid.uuid4()),
        "question_id": str(uuid.uuid4()),
        "language": "python",
        "source_code": "print(1)",
        "answer": {},
        "is_dry_run": False,
    }
    question = {
        "type": "code",
        "payload": {},
        "test_cases": [
            {"ordinal": 0, "stdin": "", "expected_stdout": "1", "is_sample": True, "weight": 1.0}
        ],
        "time_limit_ms": 5000,
        "memory_limit_mb": 256,
    }
    body = _evaluation_request(snapshot, question)
    required = {
        "submission_id",
        "question_id",
        "question_type",
        "language",
        "source_code",
        "answer",
        "payload",
        "test_cases",
        "time_limit_ms",
        "memory_limit_mb",
        "is_dry_run",
    }
    assert required <= set(body)
