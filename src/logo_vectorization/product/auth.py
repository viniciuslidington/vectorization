"""Single-owner authentication for the hosted editor."""

from hashlib import sha256
from hmac import compare_digest
from secrets import token_urlsafe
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
        self._sessions: dict[str, float] = {}

    def authenticated(self, request: Request) -> bool:
        token = request.cookies.get(SESSION_COOKIE, "")
        return self._sessions.get(token, 0) > monotonic()

    def accepts(self, access_key: str) -> bool:
        return compare_digest(self._key_digest, sha256(access_key.encode()).digest())

    def start(self, request: Request, response: Response) -> None:
        now = monotonic()
        self._sessions = {
            token: expires for token, expires in self._sessions.items() if expires > now
        }
        self._sessions.pop(request.cookies.get(SESSION_COOKIE, ""), None)
        if len(self._sessions) >= _MAX_SESSIONS:
            del self._sessions[next(iter(self._sessions))]
        token = token_urlsafe(32)
        self._sessions[token] = now + SESSION_SECONDS
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=SESSION_SECONDS,
            secure=True,
            httponly=True,
            samesite="strict",
        )

    def end(self, request: Request, response: Response) -> None:
        self._sessions.pop(request.cookies.get(SESSION_COOKIE, ""), None)
        response.delete_cookie(
            SESSION_COOKIE, secure=True, httponly=True, samesite="strict"
        )
