"""Enums shared across service boundaries.

These are the *published language* of the system: values that travel in API
responses, internal calls and events. A service may keep enums that nobody
else sees in its own code; anything here is a contract, and changing a value
is a breaking change for every consumer.
"""

from __future__ import annotations

import enum


class UserRole(enum.StrEnum):
    STUDENT = "student"
    INTERVIEWER = "interviewer"
    ADMIN = "admin"


class QuestionType(enum.StrEnum):
    CODE = "code"
    MCQ = "mcq"
    SQL = "sql"
    SYSTEM_DESIGN = "system_design"
    BEHAVIORAL = "behavioral"


class Difficulty(enum.StrEnum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class SubmissionStatus(enum.StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TestCaseOutcome(enum.StrEnum):
    PASSED = "passed"
    WRONG_ANSWER = "wrong_answer"
    TIMEOUT = "timeout"
    RUNTIME_ERROR = "runtime_error"
    COMPILE_ERROR = "compile_error"
    MEMORY_EXCEEDED = "memory_exceeded"
    OUTPUT_TRUNCATED = "output_truncated"
    INTERNAL_ERROR = "internal_error"


class SessionStatus(enum.StrEnum):
    ACTIVE = "active"
    SUBMITTED = "submitted"
    AUTO_SUBMITTED = "auto_submitted"
    EXPIRED = "expired"
    ABANDONED = "abandoned"


class ViolationKind(enum.StrEnum):
    TAB_BLUR = "tab_blur"
    FULLSCREEN_EXIT = "fullscreen_exit"
    PASTE_LARGE = "paste_large"
    COPY = "copy"
    DEVTOOLS = "devtools"
    MULTIPLE_SESSIONS = "multiple_sessions"


class ViolationAction(enum.StrEnum):
    WARNED = "warned"
    LOGGED = "logged"
    AUTO_SUBMITTED = "auto_submitted"


class RoomStatus(enum.StrEnum):
    WAITING = "waiting"
    LIVE = "live"
    ENDED = "ended"


class RoomRole(enum.StrEnum):
    INTERVIEWER = "interviewer"
    CANDIDATE = "candidate"
    OBSERVER = "observer"


class AIPurpose(enum.StrEnum):
    CODE_REVIEW = "code_review"
    FOLLOW_UP = "follow_up"
    HINT = "hint"
    QUESTION_GEN = "question_gen"
    BEHAVIORAL_GRADE = "behavioral_grade"
    SESSION_DEBRIEF = "session_debrief"
