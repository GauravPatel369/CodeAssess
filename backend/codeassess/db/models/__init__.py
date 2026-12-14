"""SQLAlchemy models.

Every model must be imported here: Alembic's autogenerate walks
``Base.metadata``, and a model that is never imported is invisible to it --
which silently produces migrations that drop nothing and create nothing.
"""

from codeassess.db.base import Base
from codeassess.db.models.ai import AIInteraction
from codeassess.db.models.question import Question, TestCase
from codeassess.db.models.room import InterviewRoom, RoomEvent, RoomParticipant
from codeassess.db.models.session import SessionItem, TestSession, Violation
from codeassess.db.models.submission import Submission, SubmissionResult
from codeassess.db.models.user import RefreshToken, TopicMastery, User

__all__ = [
    "AIInteraction",
    "Base",
    "InterviewRoom",
    "Question",
    "RefreshToken",
    "RoomEvent",
    "RoomParticipant",
    "SessionItem",
    "Submission",
    "SubmissionResult",
    "TestCase",
    "TestSession",
    "TopicMastery",
    "User",
    "Violation",
]
