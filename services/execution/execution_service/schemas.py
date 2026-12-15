"""Wire format for the execution service's internal API.

These mirror the frozen dataclasses the strategies use (EvaluationContext,
EvaluationResult) so the grading code itself did not change when it moved out
of the monolith: the API layer converts JSON to the same dataclasses.
"""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel, Field

from codeassess_common.enums import TestCaseOutcome


class TestCaseIn(BaseModel):
    id: uuid.UUID | None = None
    ordinal: int
    stdin: str = ""
    expected_stdout: str = ""
    is_sample: bool = False
    weight: float = 1.0


class EvaluateRequest(BaseModel):
    submission_id: uuid.UUID
    question_id: uuid.UUID
    question_type: str
    language: str | None = None
    source_code: str = Field(default="", max_length=200_000)
    answer: dict[str, Any] = Field(default_factory=dict)
    payload: dict[str, Any] = Field(default_factory=dict)
    test_cases: list[TestCaseIn] = Field(default_factory=list)
    time_limit_ms: int = 5000
    memory_limit_mb: int = 256
    is_dry_run: bool = False


class CaseResultOut(BaseModel):
    ordinal: int
    outcome: TestCaseOutcome
    test_case_id: uuid.UUID | None = None
    execution_ms: int = 0
    memory_kb: int = 0
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    is_visible: bool = False


class EvaluateResponse(BaseModel):
    score: float
    max_score: float
    passed: bool
    cases_passed: int
    cases_total: int
    compile_output: str = ""
    error_message: str = ""
    execution_ms: int = 0
    peak_memory_kb: int = 0
    cases: list[CaseResultOut] = Field(default_factory=list)


class ExecuteRequest(BaseModel):
    language: str
    source: str = Field(max_length=200_000)
    stdin: str = Field(default="", max_length=1_000_000)
    timeout_seconds: int | None = Field(default=None, ge=1, le=30)


class ExecuteResponse(BaseModel):
    outcome: str
    exit_code: int | None
    stdout: str
    stderr: str
    duration_ms: int
    peak_memory_kb: int = 0
    truncated: bool = False
