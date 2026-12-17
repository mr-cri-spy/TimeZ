from __future__ import annotations

import os
from logging.config import fileConfig

if os.getenv("TIMEZ_ENV") == "production":
    database_url = os.getenv("TIMEZ_API_DATABASE_URL", "")
    if not database_url.startswith("postgresql+psycopg://"):
        raise RuntimeError(
            "Production migrations require TIMEZ_API_DATABASE_URL using postgresql+psycopg://"
        )

from alembic import context
from sqlalchemy import engine_from_config, pool

from timez.api.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)
url = os.getenv("TIMEZ_API_DATABASE_URL")
if url:
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(url=config.get_main_option("sqlalchemy.url"),
                      target_metadata=target_metadata, literal_binds=True,
                      dialect_opts={"paramstyle": "named"}, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(config.get_section(config.config_ini_section) or {},
                                     prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata,
                          compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
