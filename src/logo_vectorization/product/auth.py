"""Single-owner authentication for the hosted editor."""

from hashlib import sha256
from hmac import compare_digest
from secrets import token_urlsafe
from threading import Lock
from time import monotonic

from fastapi import Request, Response
from pydantic import BaseModel

SESSION_COOKIE = "__Host-vectorization"
SESSION_SECONDS = 8 * 60 * 60
_MAX_SESSIONS = 32


class LoginRequest(BaseModel):
    access_key: str


class HostedSessions:
    def __init__(self, access_key: str) -> None:
        self._key_digest = sha256(access_key.encode()).digest()
        self._lock = Lock()
        self._sessions: dict[str, float] = {}

    def authenticated(self, request: Request) -> bool:
        return self.valid_token(request.cookies.get(SESSION_COOKIE, ""))

    def valid_token(self, token: str) -> bool:
        with self._lock:
            return self._sessions.get(token, 0) > monotonic()

    def accepts(self, access_key: str) -> bool:
        return compare_digest(self._key_digest, sha256(access_key.encode()).digest())

    def replace_token(self, previous: str, token: str) -> None:
        with self._lock:
            now = monotonic()
            self._sessions = {
                token: expires
                for token, expires in self._sessions.items()
                if expires > now
            }
            self._sessions.pop(previous, None)
            if len(self._sessions) >= _MAX_SESSIONS:
                del self._sessions[next(iter(self._sessions))]
            self._sessions[token] = now + SESSION_SECONDS

    def start(self, request: Request, response: Response) -> None:
        token = token_urlsafe(32)
        self.replace_token(request.cookies.get(SESSION_COOKIE, ""), token)
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=SESSION_SECONDS,
            secure=True,
            httponly=True,
            samesite="strict",
        )

    def revoke_token(self, token: str) -> None:
        with self._lock:
            self._sessions.pop(token, None)

    def end(self, request: Request, response: Response) -> None:
        self.revoke_token(request.cookies.get(SESSION_COOKIE, ""))
        response.delete_cookie(
            SESSION_COOKIE, secure=True, httponly=True, samesite="strict"
        )
