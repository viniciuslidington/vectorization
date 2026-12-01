"""PostgreSQL-backed browser login sessions."""

from hashlib import sha256

from ..auth import SESSION_SECONDS, HostedSessions
from .connection import Database


class DbSessions(HostedSessions):
    def __init__(self, key: str, database: Database) -> None:
        super().__init__(key)
        self.database = database
        self.prefix = sha256(key.encode()).hexdigest()

    def _digest(self, token: str) -> str:
        return sha256((self.prefix + token).encode()).hexdigest()

    def valid_token(self, token: str) -> bool:
        with self.database.connect() as db:
            return (
                db.execute(
                    "SELECT 1 FROM vec_session WHERE token=%s AND expires > now()",
                    (self._digest(token),),
                ).fetchone()
                is not None
            )

    def replace_token(self, previous: str, token: str) -> None:
        with self.database.connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(438190, 2)")
            db.execute(
                "DELETE FROM vec_session WHERE expires <= now() OR token=%s",
                (self._digest(previous),),
            )
            db.execute(
                "DELETE FROM vec_session WHERE token IN (SELECT token FROM vec_session ORDER BY expires DESC OFFSET 31)"
            )
            db.execute(
                "INSERT INTO vec_session VALUES (%s, now() + make_interval(secs => %s))",
                (self._digest(token), SESSION_SECONDS),
            )

    def revoke_token(self, token: str) -> None:
        with self.database.connect() as db:
            db.execute("DELETE FROM vec_session WHERE token=%s", (self._digest(token),))
