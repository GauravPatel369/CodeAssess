"""Alembic environment for the assessment service.

This service's migrations run against its own database only, and record their
progress in that database's own alembic_version table.
"""

from codeassess_common.migrations import run_migrations
from assessment_service.config import settings
from assessment_service.models import Base

run_migrations(Base.metadata, settings)
