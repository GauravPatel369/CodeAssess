"""Shared Alembic environment.

Each service keeps its own ``alembic/`` folder, its own migration history and
its own ``alembic_version`` table, in its own database. That independence is
the point: a service can change its schema and deploy without coordinating a
migration with anyone else. Only the boilerplate is shared, here.

A service's ``alembic/env.py`` is just:

    from codeassess_common.migrations import run_migrations
    from my_service.config import settings
    from my_service.models import Base
    run_migrations(Base.metadata, settings)
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import MetaData, create_engine, pool

from codeassess_common.config import ServiceSettings


def run_migrations(metadata: MetaData, settings: ServiceSettings) -> None:
    config = context.config
    if config.config_file_name is not None:
        fileConfig(config.config_file_name, disable_existing_loggers=False)
    url = settings.sync_database_url
    config.set_main_option("sqlalchemy.url", url)

    common = {
        "target_metadata": metadata,
        # Without compare_type, String(80) -> String(120) autogenerates as no change.
        "compare_type": True,
        "compare_server_default": True,
    }

    if context.is_offline_mode():
        context.configure(
            url=url, literal_binds=True, dialect_opts={"paramstyle": "named"}, **common
        )
        with context.begin_transaction():
            context.run_migrations()
        return

    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, **common)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
