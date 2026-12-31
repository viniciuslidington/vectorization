"""Programmatic and CLI entry points for Alembic database migrations."""

import argparse
import logging
import sys
import threading
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from ..settings import load_settings

_ALEMBIC_LOCK = threading.Lock()


def alembic_url(url: str) -> str:
    """Convert a postgres:// or postgresql:// URL into postgresql+psycopg://."""
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def _alembic_config(url: str | None = None) -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parent))
    if url is not None:
        config.set_main_option("sqlalchemy.url", alembic_url(url).replace("%", "%%"))
    return config


def head_revision() -> str:
    """Return the single head revision defined in the migrations directory."""
    script = ScriptDirectory.from_config(_alembic_config())
    head = script.get_current_head()
    if head is None:
        raise RuntimeError("No Alembic head revision found.")
    return head


def upgrade(url: str, revision: str = "head") -> None:
    """Migrate the target PostgreSQL database to the requested Alembic revision."""
    config = _alembic_config(url)
    with _ALEMBIC_LOCK:
        if revision == "base" or revision.startswith("-"):
            command.downgrade(config, revision)
            return
        command.upgrade(config, revision)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for logo-vectorize-migrate."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="head")
    args = parser.parse_args(argv)
    settings = load_settings()
    if not settings.database_url:
        print(
            "Set DATABASE_URL to the target PostgreSQL database before migrating.",
            file=sys.stderr,
        )
        return 2
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    upgrade(settings.database_url, revision=args.revision)
    return 0
