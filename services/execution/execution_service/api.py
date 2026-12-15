"""Internal API: evaluate a submission, run a snippet, list languages.

Every route here is internal-only. Nothing outside the cluster can ask this
service to run code; only the submission service (grading) and the room
service (the "Run" button) can, and the gateway does not route here at all.

Handlers are plain ``def``, so FastAPI runs them on its thread pool and a
ten-second sandbox run does not block the event loop. A semaphore bounds how
many run at once per replica.
"""

from __future__ import annotations

import threading

from fastapi import APIRouter, HTTPException, status

from codeassess_common.auth import InternalOnly
from codeassess_common.logging import get_logger
from execution_service.config import settings
from execution_service.sandbox import ExecutionRequest, get_sandbox, supported_languages
from execution_service.schemas import (
    CaseResultOut,
    EvaluateRequest,
    EvaluateResponse,
    ExecuteRequest,
    ExecuteResponse,
)
from execution_service.strategies import (
    EvaluationContext,
    TestCaseSpec,
    UnsupportedQuestionTypeError,
    build_strategy,
)

log = get_logger(__name__)
router = APIRouter(prefix="/internal", tags=["internal"], dependencies=[InternalOnly])

_slots = threading.BoundedSemaphore(settings.execution_max_concurrency)
# Wait this long for a free slot before telling the caller to try again. The
# grader treats a 503 as an infrastructure failure and requeues the job.
SLOT_WAIT_SECONDS = 30


class _Slot:
    def __enter__(self) -> None:
        if not _slots.acquire(timeout=SLOT_WAIT_SECONDS):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"code": "execution_busy", "message": "All sandbox slots are busy"},
            )

    def __exit__(self, *_: object) -> None:
        _slots.release()


@router.get("/languages")
def languages() -> dict[str, list[str]]:
    return {"languages": supported_languages()}


@router.post("/evaluate", response_model=EvaluateResponse)
def evaluate(body: EvaluateRequest) -> EvaluateResponse:
    """Grade one submission against the test cases it was sent.

    This service never stores test cases. The caller sends them per request,
    so the answer key lives only in the question service's database and
    passes through here in memory.
    """
    ctx = EvaluationContext(
        submission_id=body.submission_id,
        question_id=body.question_id,
        question_type=body.question_type,
        language=body.language,
        source_code=body.source_code,
        answer=body.answer,
        payload=body.payload,
        test_cases=tuple(
            TestCaseSpec(
                id=tc.id,
                ordinal=tc.ordinal,
                stdin=tc.stdin,
                expected_stdout=tc.expected_stdout,
                is_sample=tc.is_sample,
                weight=tc.weight,
            )
            for tc in body.test_cases
        ),
        time_limit_ms=body.time_limit_ms,
        memory_limit_mb=body.memory_limit_mb,
        is_dry_run=body.is_dry_run,
    )

    try:
        strategy = build_strategy(ctx.question_type)
    except UnsupportedQuestionTypeError as exc:
        # 422: the request is understood but can never succeed. The grader
        # fails the submission permanently instead of retrying it.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "unsupported_question_type", "message": str(exc)},
        ) from exc

    with _Slot():
        result = strategy.evaluate(ctx)

    log.info(
        "evaluation.done",
        submission_id=str(body.submission_id),
        type=body.question_type,
        cases=f"{result.cases_passed}/{result.cases_total}",
        score=result.score,
    )
    return EvaluateResponse(
        score=result.score,
        max_score=result.max_score,
        passed=result.passed,
        cases_passed=result.cases_passed,
        cases_total=result.cases_total,
        compile_output=result.compile_output,
        error_message=result.error_message,
        execution_ms=result.execution_ms,
        peak_memory_kb=result.peak_memory_kb,
        cases=[
            CaseResultOut(
                ordinal=c.ordinal,
                outcome=c.outcome,
                test_case_id=c.test_case_id,
                execution_ms=c.execution_ms,
                memory_kb=c.memory_kb,
                exit_code=c.exit_code,
                stdout=c.stdout,
                stderr=c.stderr,
                is_visible=c.is_visible,
            )
            for c in result.cases
        ],
    )


@router.post("/execute", response_model=ExecuteResponse)
def execute(body: ExecuteRequest) -> ExecuteResponse:
    """Run a snippet once, ungraded. Used by the interview room's Run button."""
    if body.language not in supported_languages():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "unsupported_language",
                "message": f"Supported languages: {', '.join(supported_languages())}",
                "field": "language",
            },
        )
    with _Slot():
        result = get_sandbox().execute(
            ExecutionRequest(
                language=body.language,
                source=body.source,
                stdin=body.stdin,
                timeout_seconds=body.timeout_seconds,
            )
        )
    return ExecuteResponse(
        outcome=result.outcome.value,
        exit_code=result.exit_code,
        stdout=result.stdout,
        stderr=result.stderr,
        duration_ms=result.duration_ms,
        peak_memory_kb=result.peak_memory_kb,
        truncated=result.truncated,
    )
