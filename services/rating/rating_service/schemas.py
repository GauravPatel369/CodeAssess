from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from codeassess_common.enums import Difficulty
from codeassess_common.schemas import ORMModel


class TopicOut(ORMModel):
    topic: str
    rating: float
    attempts: int
    passes: int
    last_difficulty: Difficulty | None
    last_attempted_at: datetime | None


class MyRating(BaseModel):
    rating: float
    attempts: int
    topics: list[TopicOut] = Field(default_factory=list)


class UserProfile(BaseModel):
    """What the assessment service needs to build an adaptive test."""

    user_id: uuid.UUID
    rating: float
    solved_question_ids: list[uuid.UUID]
