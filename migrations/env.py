"""Alembic environment. The URL comes from DATABASE_URL (never from a file).

Migrations here are written by hand and use the database inspector, so only
online mode is supported. Logging is intentionally not reconfigured here.
"""
from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.core.settings import ConfigError, get_settings

target_metadata = None


def run_migrations_online() -> None:
    url = get_settings().database_url
    if not url:
        raise ConfigError("DATABASE_URL is not set.")
    engine = create_engine(url, poolclass=NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    raise RuntimeError("Offline mode is not supported; run `alembic upgrade head` online.")
run_migrations_online()
