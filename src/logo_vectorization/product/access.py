"""Private access for the single-process editor and its API."""

from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from hashlib import scrypt, sha256
from hmac import compare_digest
from secrets import token_bytes, token_urlsafe
from threading import BoundedSemaphore, Lock
from time import monotonic
from urllib.parse import urlsplit

from .contracts import WorkspaceAccess
from .state import ApiError, Registry

SESSION_SECONDS = 8 * 3600
_LOOPBACK = {"localhost", "127.0.0.1"}


def _session_required() -> ApiError:
    return ApiError(401, "SIGN_IN_REQUIRED", "Sign in to use the editor.")


@dataclass(frozen=True)
class AccessSettings:
    email: str
    password: str = field(repr=False)
    public_origin: str | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "AccessSettings | None":
        origin = env.get("VECTORIZATION_PUBLIC_ORIGIN")
        email = env.get("VECTORIZATION_EMAIL")
        password = env.get("VECTORIZATION_PASSWORD")
        if env.get("VECTORIZATION_DEV_LOGIN") == "1":
            if origin is not None or email is not None or password is not None:
                raise ValueError(
                    "Development login requires a local origin and no configured account."
                )
            return cls("admin", "admin")
        if origin is None and email is None and password is None:
            return None
        if (
            not email
            or email != email.strip()
            or email.count("@") != 1
            or any(char.isspace() for char in email)
            or not all(email.split("@"))
            or len(email) > 254
            or not password
            or not 16 <= len(password.encode()) <= 1024
        ):
            raise ValueError(
                "Set VECTORIZATION_EMAIL and VECTORIZATION_PASSWORD (16–1024 bytes)."
            )
        if origin is not None:
            parsed = urlsplit(origin)
            if (
                not parsed.hostname
                or parsed.hostname in _LOOPBACK
                or ":" in parsed.hostname
                or parsed.username is not None
                or parsed.port == 0
                or origin != f"https://{parsed.netloc}"
                or parsed.netloc != parsed.netloc.lower()
                or "*" in parsed.netloc
                or any(char.isspace() for char in origin)
            ):
                raise ValueError(
                    "VECTORIZATION_PUBLIC_ORIGIN must be a public HTTPS origin."
                )
            port = parsed.port
            if port == 443:
                raise ValueError(
                    "Omit the default HTTPS port in VECTORIZATION_PUBLIC_ORIGIN."
                )
        return cls(email.lower(), password, origin)

    @property
    def host(self) -> str | None:
        return urlsplit(self.public_origin).hostname if self.public_origin else None

    @property
    def cookie(self) -> str:
        return "__Host-vectorization" if self.public_origin else "vectorization_local"


class AccessGate:
    def __init__(self, settings: AccessSettings, registry: Registry) -> None:
        self.email = settings.email
        self._email_hash = sha256(self.email.encode()).digest()
        self._salt = token_bytes(16)
        self._password_hash = self._derive(settings.password)
        self._registry = registry
        self._sessions: dict[str, float] = {}
        self._attempts: deque[float] = deque()
        self._lock = Lock()
        self._slots = BoundedSemaphore(2)

    def _derive(self, password: str) -> bytes:
        return scrypt(
            password.encode(), salt=self._salt, n=2**15, r=8, p=1, maxmem=64 * 1024**2
        )

    @staticmethod
    def _key(token: str) -> str | None:
        return (
            sha256(token.encode("ascii")).hexdigest()
            if len(token) == 43 and token.isascii()
            else None
        )

    def _drop(self, key: str) -> None:
        if self._sessions.pop(key, None) is not None:
            self._registry.revoke_owner(key)

    def _expire(self, now: float) -> None:
        for key, until in tuple(self._sessions.items()):
            if until <= now:
                self._drop(key)

    def sweep(self) -> None:
        with self._lock:
            self._expire(monotonic())

    def owner(self, token: str) -> str | None:
        key = self._key(token)
        with self._lock:
            self._expire(monotonic())
            return key if key is not None and key in self._sessions else None

    def sign_in(self, email: str, password: str, current: str) -> str:
        with self._lock:
            now = monotonic()
            while self._attempts and now - self._attempts[0] >= 60:
                self._attempts.popleft()
            if len(self._attempts) >= 12 or not self._slots.acquire(blocking=False):
                raise ApiError(
                    429, "LOGIN_THROTTLED", "Try signing in again in a minute."
                )
            self._attempts.append(now)
        try:
            password_matches = compare_digest(
                self._derive(password), self._password_hash
            )
            email_matches = compare_digest(
                sha256(email.strip().lower().encode()).digest(), self._email_hash
            )
        finally:
            self._slots.release()
        if not (password_matches and email_matches):
            raise ApiError(
                401, "INVALID_CREDENTIALS", "Email or password is incorrect."
            )
        token = token_urlsafe(32)
        key = sha256(token.encode("ascii")).hexdigest()
        with self._lock:
            now = monotonic()
            self._expire(now)
            if previous := self._key(current):
                self._drop(previous)
            if len(self._sessions) >= 32:
                raise ApiError(429, "CAPACITY", "Too many active sessions.")
            self._sessions[key] = now + SESSION_SECONDS
            self._attempts.clear()
        return token

    def sign_out(self, token: str) -> None:
        if key := self._key(token):
            with self._lock:
                self._drop(key)

    def create_workspace(self, owner: str) -> WorkspaceAccess:
        with self._lock:
            self._expire(monotonic())
            if owner not in self._sessions:
                raise _session_required()
            return self._registry.create(owner=owner)
