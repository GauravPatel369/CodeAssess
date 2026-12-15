from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from codeassess_common.db import Database
from submission_service.config import settings

db = Database(settings)

DbSession = Annotated[AsyncSession, Depends(db.get_session)]
