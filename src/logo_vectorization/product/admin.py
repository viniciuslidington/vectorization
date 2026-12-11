"""Administrative CLI entry point (`logo-vectorize-admin`, SPEC-19 LCH-04)."""

from __future__ import annotations

import argparse
import sys

from .identity.service import IdentityService
from .platform.clock import SystemClock
from .platform.db import DatabasePool
from .platform.ratelimit import PostgresRateLimiter
from .settings import load_settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="logo-vectorize-admin",
        description="Administrative commands for Vetoriza product accounts.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    disable_cmd = sub.add_parser(
        "disable-user",
        help="Disable a user account and revoke all active sessions.",
    )
    disable_cmd.add_argument("email", help="Target user email address.")

    args = parser.parse_args(argv)
    settings = load_settings()
    if not settings.database_url:
        print("Set DATABASE_URL before running logo-vectorize-admin.", file=sys.stderr)
        return 2

    db = DatabasePool(
        settings.database_url,
        min_size=settings.db_pool_min,
        max_size=settings.db_pool_max,
    )
    try:
        db.require_schema()
        clock = SystemClock()
        service = IdentityService(
            db=db,
            settings=settings,
            rate_limiter=PostgresRateLimiter(db, clock),
            clock=clock,
        )
        if args.command == "disable-user":
            found = service.disable_user_by_email(args.email)
            if not found:
                print("User not found.", file=sys.stderr)
                return 1
            print("User disabled and all sessions revoked.")
            return 0
    finally:
        db.close()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
