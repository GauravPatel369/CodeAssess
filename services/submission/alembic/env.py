"""Alembic environment for the submission service.

This service's migrations run against its own database only, and record their
progress in that database's own alembic_version table.
"""

from codeassess_common.migrations import run_migrations
from submission_service.config import settings
from submission_service.models import Base

run_migrations(Base.metadata, settings)
