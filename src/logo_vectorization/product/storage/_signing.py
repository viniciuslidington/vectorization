"""HMAC-signed URL tokens for local dev/test MemoryBlobStore and FsBlobStore."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import parse_qs, urlencode, urlsplit

from ..platform.clock import Clock
from .models import (
    Disposition,
    format_content_disposition,
    validate_blob_key,
)


@dataclass(frozen=True)
class LocalSignedPayload:
    """Verified local signed URL payload."""

    op: Literal["GET", "PUT"]
    key: str
    expires_at: int
    disposition: Disposition
    filename: str | None
    content_type: str | None
    content_length: int | None


class LocalUrlSigner:
    """Issues and verifies HMAC-SHA256 signed URLs for non-S3 storage adapters."""

    def __init__(
        self,
        *,
        clock: Clock,
        secret: bytes | None = None,
        base_url: str = "/_dev/storage",
    ) -> None:
        self._clock = clock
        self._secret = secret or secrets.token_bytes(32)
        self._base_url = base_url.rstrip("/") or "/_dev/storage"

    def sign_get(
        self,
        key: str,
        *,
        ttl_s: int,
        filename: str | None,
        disposition: Disposition,
        content_type: str | None,
    ) -> str:
        clean_key = validate_blob_key(key)
        exp = int(self._clock.now().timestamp()) + ttl_s
        payload: dict[str, object] = {
            "op": "GET",
            "k": clean_key,
            "exp": exp,
            "disp": disposition,
        }
        if filename is not None:
            payload["fn"] = filename
        if content_type is not None:
            payload["ct"] = content_type
        token = self._encode(payload)
        return f"{self._base_url}?{urlencode({'token': token})}"

    def sign_put(
        self,
        key: str,
        *,
        ttl_s: int,
        content_length: int,
        content_type: str,
    ) -> tuple[str, datetime]:
        clean_key = validate_blob_key(key)
        expires_at = self._clock.now() + timedelta(seconds=ttl_s)
        exp = int(expires_at.timestamp())
        payload: dict[str, object] = {
            "op": "PUT",
            "k": clean_key,
            "exp": exp,
            "len": content_length,
            "ct": content_type,
        }
        token = self._encode(payload)
        return f"{self._base_url}?{urlencode({'token': token})}", expires_at

    def verify_url(self, url_or_token: str) -> LocalSignedPayload:
        token = url_or_token
        if "?" in url_or_token or url_or_token.startswith(("http://", "https://", "/")):
            parsed = urlsplit(url_or_token)
            tokens = parse_qs(parsed.query).get("token")
            if not tokens:
                raise ValueError("Missing signed URL token.")
            token = tokens[0]
        return self.verify_token(token)

    def verify_token(self, token: str) -> LocalSignedPayload:
        try:
            body_b64, sig_b64 = token.split(".", 1)
        except ValueError as exc:
            raise ValueError("Malformed signed token.") from exc
        expected_sig = hmac.new(
            self._secret, body_b64.encode("ascii"), hashlib.sha256
        ).digest()
        try:
            actual_sig = base64.urlsafe_b64decode(sig_b64 + "=" * ((-len(sig_b64)) % 4))
            raw_json = base64.urlsafe_b64decode(body_b64 + "=" * ((-len(body_b64)) % 4))
        except ValueError as exc:
            raise ValueError("Invalid token encoding.") from exc
        if not hmac.compare_digest(expected_sig, actual_sig):
            raise ValueError("Invalid signed token signature.")
        data = json.loads(raw_json.decode("utf-8"))
        exp = int(data["exp"])
        if int(self._clock.now().timestamp()) > exp:
            raise ValueError("Signed URL has expired.")
        op = data["op"]
        if op not in {"GET", "PUT"}:
            raise ValueError("Invalid signed operation.")
        disp: Disposition = (
            "attachment" if data.get("disp") == "attachment" else "inline"
        )
        return LocalSignedPayload(
            op=op,
            key=validate_blob_key(str(data["k"])),
            expires_at=exp,
            disposition=disp,
            filename=str(data["fn"]) if data.get("fn") is not None else None,
            content_type=str(data["ct"]) if data.get("ct") is not None else None,
            content_length=int(data["len"]) if data.get("len") is not None else None,
        )

    def _encode(self, payload: dict[str, object]) -> str:
        raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        body_b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
        sig = hmac.new(self._secret, body_b64.encode("ascii"), hashlib.sha256).digest()
        sig_b64 = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
        return f"{body_b64}.{sig_b64}"

    @staticmethod
    def content_disposition_for(payload: LocalSignedPayload) -> str:
        return format_content_disposition(payload.disposition, payload.filename)
