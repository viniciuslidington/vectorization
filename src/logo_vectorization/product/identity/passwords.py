"""Argon2id password hashing, constant-time verification, and email/password policies."""

from __future__ import annotations

import gzip
import re
from functools import lru_cache
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from ..platform.errors import AppError

MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 128

_EMAIL_FORMAT_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)

DISPOSABLE_EMAIL_DOMAINS: frozenset[str] = frozenset(
    {
        "10minutemail.com",
        "10minutemail.net",
        "20minutemail.com",
        "burnermail.io",
        "dispostable.com",
        "dropmail.me",
        "emailondeck.com",
        "fakeinbox.com",
        "getairmail.com",
        "getnada.com",
        "guerrillamail.biz",
        "guerrillamail.com",
        "guerrillamail.de",
        "guerrillamail.info",
        "guerrillamail.net",
        "guerrillamail.org",
        "harakirimail.com",
        "incognitomail.org",
        "inboxkitten.com",
        "jetable.org",
        "mailcatch.com",
        "maildrop.cc",
        "mailinator.com",
        "mailinator.net",
        "mailinator.org",
        "mailnesia.com",
        "mintemail.com",
        "mohmal.com",
        "mytemp.email",
        "sharklasers.com",
        "spam4.me",
        "spamgourmet.com",
        "temp-mail.io",
        "temp-mail.org",
        "tempail.com",
        "tempinbox.com",
        "tempmail.com",
        "tempmail.net",
        "tempmailo.com",
        "throwawaymail.com",
        "trashmail.com",
        "trashmail.de",
        "trashmail.me",
        "trashmail.net",
        "wegwerfmail.de",
        "yopmail.com",
        "yopmail.fr",
        "yopmail.net",
    }
)

_PASSWORD_HASHER = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=1,
    hash_len=32,
    salt_len=16,
)

# Pre-computed once at import time so missing-user logins perform identical Argon2id work.
_DUMMY_PASSWORD_HASH: str = _PASSWORD_HASHER.hash(
    "constant-time-dummy-password-verification-value"
)


@lru_cache(maxsize=1)
def load_common_passwords() -> frozenset[str]:
    """Load the 10k common password set from the packaged gzipped list."""
    path = Path(__file__).resolve().parent / "common_passwords_10k.txt.gz"
    raw = gzip.decompress(path.read_bytes()).decode("utf-8")
    return frozenset(line.strip().lower() for line in raw.splitlines() if line.strip())


def normalize_and_validate_email(raw_email: str) -> str:
    """Normalize (trim + lowercase) and validate email syntax."""
    email = raw_email.strip().lower()
    if (
        not email
        or len(email) > 254
        or any(ord(ch) < 32 for ch in email)
        or _EMAIL_FORMAT_RE.fullmatch(email) is None
    ):
        raise AppError(422, "INVALID_REQUEST", "Informe um endereço de email válido.")
    return email


def is_disposable_email(email: str) -> bool:
    """Return True if the email domain is on the disposable email blocklist."""
    _, _, domain = email.rpartition("@")
    return domain.lower() in DISPOSABLE_EMAIL_DOMAINS


def validate_password(password: str) -> None:
    """Enforce SPEC-13 AUTH-02 length (10-128) and 10k common password rules."""
    if len(password) < MIN_PASSWORD_LENGTH or len(password) > MAX_PASSWORD_LENGTH:
        raise AppError(
            422,
            "WEAK_PASSWORD",
            f"A senha deve ter entre {MIN_PASSWORD_LENGTH} e {MAX_PASSWORD_LENGTH} caracteres.",
        )
    if password.lower() in load_common_passwords():
        raise AppError(
            422,
            "WEAK_PASSWORD",
            "Esta senha é muito comum. Escolha uma senha mais segura.",
        )


def hash_password(password: str) -> str:
    """Hash a validated password with Argon2id."""
    return _PASSWORD_HASHER.hash(password)


def verify_password(stored_hash: str | None, candidate: str) -> tuple[bool, bool]:
    """Verify candidate password in constant time.

    Returns (verified, needs_rehash). When `stored_hash` is None, verifies against
    `_DUMMY_PASSWORD_HASH` so missing users and Google-only accounts spend the same
    Argon2id CPU time as wrong-password attempts.
    """
    target = stored_hash if stored_hash is not None else _DUMMY_PASSWORD_HASH
    try:
        _PASSWORD_HASHER.verify(target, candidate)
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return (False, False)
    if stored_hash is None:
        return (False, False)
    return (True, _PASSWORD_HASHER.check_needs_rehash(stored_hash))
