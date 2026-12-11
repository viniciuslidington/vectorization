"""Structured JSON logging with HMAC pseudonymized user IDs and zero PII."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

PRODUCT_LOGGER_NAME = "logo_vectorization.product"

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_FORBIDDEN_KEYS = frozenset(
    {
        "email",
        "email_at_link",
        "filename",
        "file_name",
        "token",
        "access_token",
        "refresh_token",
        "id_token",
        "csrf_token",
        "x-csrf-token",
        "password",
        "new_password",
        "current_password",
        "password_hash",
        "secret",
        "cookie",
        "cookies",
        "set-cookie",
        "authorization",
        "code_verifier",
        "code",
        "nonce",
        "invite_code",
        "query",
    }
)


def pseudonymize_user_id(user_id: UUID | str, hmac_key: bytes) -> str:
    """Return a non-reversible HMAC pseudonym for logging user_id (LCH-05)."""
    digest = hmac.new(
        hmac_key, str(user_id).encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return f"u_{digest[:24]}"


def scrub_text(value: str) -> str:
    """Redact emails and Bearer tokens from free-form log strings."""
    cleaned = _EMAIL_RE.sub("[redacted-email]", value)
    cleaned = _BEARER_RE.sub("Bearer [redacted]", cleaned)
    return cleaned


def sanitize_log_fields(fields: Mapping[str, Any]) -> dict[str, Any]:
    """Strip forbidden PII/secret keys and scrub nested strings."""
    sanitized: dict[str, Any] = {}
    for key, val in fields.items():
        lowered = key.lower()
        if lowered in _FORBIDDEN_KEYS:
            continue
        if isinstance(val, Mapping):
            sanitized[key] = sanitize_log_fields(val)
        elif isinstance(val, str):
            sanitized[key] = scrub_text(val)
        elif isinstance(val, UUID):
            sanitized[key] = str(val)
        else:
            sanitized[key] = val
    return sanitized


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON with strict PII scrubbing."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": scrub_text(record.getMessage()),
        }
        structured = getattr(record, "structured_fields", None)
        if isinstance(structured, Mapping):
            payload.update(sanitize_log_fields(structured))
        if record.exc_info and record.exc_info[0] is not None:
            payload["exception_type"] = record.exc_info[0].__name__
            if record.exc_info[1] is not None:
                payload["exception_message"] = scrub_text(str(record.exc_info[1]))
        return json.dumps(payload, separators=(",", ":"), default=str)


def get_product_logger() -> logging.Logger:
    """Return the product structured logger, ensuring JSON formatting if unconfigured."""
    logger = logging.getLogger(PRODUCT_LOGGER_NAME)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    else:
        for existing_handler in logger.handlers:
            if not isinstance(existing_handler.formatter, JsonLogFormatter):
                existing_handler.setFormatter(JsonLogFormatter())
    return logger


def log_structured(
    logger: logging.Logger,
    level: int,
    event: str,
    **fields: Any,
) -> None:
    """Emit a structured JSON log event with PII fields stripped."""
    clean = sanitize_log_fields({"event": event, **fields})
    logger.log(level, event, extra={"structured_fields": clean})
