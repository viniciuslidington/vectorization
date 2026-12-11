"""Alembic migration runner serialized with a PostgreSQL advisory lock."""

from alembic import context
from sqlalchemy import create_engine, pool, text

_MIGRATION_LOCK_KEY = (438190, 9)


def run_migrations_online() -> None:
    url = context.config.get_main_option("sqlalchemy.url")
    if not url:
        raise RuntimeError("sqlalchemy.url must be configured for migrations.")
    connectable = create_engine(url, poolclass=pool.NullPool)
    try:
        with connectable.connect() as connection:
            connection.execute(
                text("SELECT pg_advisory_lock(:key1, :key2)"),
                {"key1": _MIGRATION_LOCK_KEY[0], "key2": _MIGRATION_LOCK_KEY[1]},
            )
            connection.commit()
            try:
                context.configure(connection=connection, target_metadata=None)
                with context.begin_transaction():
                    context.run_migrations()
            finally:
                if connection.in_transaction():
                    connection.rollback()
                connection.execute(
                    text("SELECT pg_advisory_unlock(:key1, :key2)"),
                    {"key1": _MIGRATION_LOCK_KEY[0], "key2": _MIGRATION_LOCK_KEY[1]},
                )
                connection.commit()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    raise RuntimeError("Offline migrations are not supported.")

run_migrations_online()
