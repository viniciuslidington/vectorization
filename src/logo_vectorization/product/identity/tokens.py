"""JWT access tokens (HS256 key ring), HMAC opaque token hashing, CSRF, and AES-GCM OAuth cookies."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import jwt
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from jwt import InvalidTokenError

from ..platform.clock import Clock, SystemClock
from ..platform.errors import AppError
from ..platform.ids import new_uuid7

ACCESS_TOKEN_TTL_SECONDS = 600
JWT_LEEWAY_SECONDS = 30
_OAUTH_AAD = b"vz_oauth_v1"


@dataclass(frozen=True)
class SigningKey:
    """One HS256 signing key identified by `kid`."""

    kid: str
    secret: bytes


@dataclass(frozen=True)
class AccessClaims:
    """Validated claims extracted from `__Host-vz_at` or Bearer JWT."""

    user_id: UUID
    sid: UUID
    token_version: int
    email_verified: bool
    jti: UUID
    issued_at: int
    expires_at: int


class AccessTokenCodec:
    """Issues and verifies short-lived HS256 JWT access tokens (AUTH-04)."""

    def __init__(
        self,
        keys: Sequence[SigningKey],
        *,
        issuer: str,
        audience: str = "vetoriza-api",
        ttl_seconds: int = ACCESS_TOKEN_TTL_SECONDS,
        leeway_seconds: int = JWT_LEEWAY_SECONDS,
        clock: Clock | None = None,
    ) -> None:
        if not keys:
            raise ValueError("At least one JWT signing key is required.")
        self._primary = keys[0]
        self._keys_by_kid: dict[str, bytes] = {k.kid: k.secret for k in keys}
        self._issuer = issuer
        self._audience = audience
        self._ttl_seconds = ttl_seconds
        self._leeway_seconds = leeway_seconds
        self._clock = clock or SystemClock()

    def issue(
        self,
        *,
        user_id: UUID,
        sid: UUID,
        token_version: int,
        email_verified: bool,
    ) -> str:
        now_ts = int(self._clock.now().timestamp())
        jti = new_uuid7(self._clock)
        payload = {
            "iss": self._issuer,
            "aud": self._audience,
            "sub": str(user_id),
            "sid": str(sid),
            "ver": token_version,
            "ev": bool(email_verified),
            "iat": now_ts,
            "nbf": now_ts,
            "exp": now_ts + self._ttl_seconds,
            "jti": str(jti),
        }
        return jwt.encode(
            payload,
            self._primary.secret,
            algorithm="HS256",
            headers={"kid": self._primary.kid},
        )

    def verify(self, token: str) -> AccessClaims:
        try:
            header = jwt.get_unverified_header(token)
        except InvalidTokenError as exc:
            raise AppError(401, "AUTH_REQUIRED", "Token de acesso inválido.") from exc

        if header.get("alg") != "HS256":
            raise AppError(401, "AUTH_REQUIRED", "Algoritmo de token não permitido.")
        kid = header.get("kid")
        if not isinstance(kid, str) or kid not in self._keys_by_kid:
            raise AppError(401, "AUTH_REQUIRED", "Chave de assinatura desconhecida.")

        secret = self._keys_by_kid[kid]
        try:
            # Signature, alg=HS256, iss, aud, and required claims are verified by PyJWT;
            # exp/nbf are checked against our injectable clock immediately below.
            decoded: dict[str, Any] = jwt.decode(
                token,
                secret,
                algorithms=["HS256"],
                issuer=self._issuer,
                audience=self._audience,
                options={
                    "require": [
                        "iss",
                        "aud",
                        "sub",
                        "sid",
                        "ver",
                        "iat",
                        "nbf",
                        "exp",
                        "jti",
                    ],
                    "verify_exp": False,
                    "verify_nbf": False,
                    "verify_iat": False,
                },
            )
        except InvalidTokenError as exc:
            raise AppError(401, "AUTH_REQUIRED", "Token de acesso inválido.") from exc

        now_ts = self._clock.now().timestamp()
        exp = decoded.get("exp")
        nbf = decoded.get("nbf")
        iat = decoded.get("iat")
        if not all(isinstance(v, (int, float)) for v in (exp, nbf, iat)):
            raise AppError(401, "AUTH_REQUIRED", "Token com timestamps inválidos.")
        assert (
            isinstance(exp, (int, float))
            and isinstance(nbf, (int, float))
            and isinstance(iat, (int, float))
        )

        if now_ts > float(exp) + self._leeway_seconds:
            raise AppError(401, "TOKEN_EXPIRED", "Sua sessão expirou.")
        if now_ts < float(nbf) - self._leeway_seconds:
            raise AppError(401, "AUTH_REQUIRED", "Token ainda não é válido.")

        try:
            user_id = UUID(str(decoded["sub"]))
            sid = UUID(str(decoded["sid"]))
            jti = UUID(str(decoded["jti"]))
            ver = decoded["ver"]
            if isinstance(ver, bool) or not isinstance(ver, int):
                raise ValueError("Invalid token version")
        except (ValueError, TypeError) as exc:
            raise AppError(401, "AUTH_REQUIRED", "Claims de token inválidas.") from exc

        return AccessClaims(
            user_id=user_id,
            sid=sid,
            token_version=ver,
            email_verified=bool(decoded.get("ev", False)),
            jti=jti,
            issued_at=int(iat),
            expires_at=int(exp),
        )


def generate_opaque_token() -> str:
    """Generate 32 random bytes encoded as URL-safe base64 (AUTH-05, AUTH-07, AUTH-08)."""
    return secrets.token_urlsafe(32)


def hash_opaque_token(token: str, pepper: bytes) -> bytes:
    """Compute HMAC-SHA256(AUTH_TOKEN_PEPPER, token) for storage in bytea columns."""
    return hmac.new(pepper, token.encode("utf-8"), hashlib.sha256).digest()


def email_lookup_hash(normalized_email: str, pepper: bytes) -> str:
    """Compute keyed hash of a normalized email for rate-limit keys."""
    return hmac.new(
        pepper, normalized_email.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def compute_csrf_token(sid: UUID, csrf_key: bytes) -> str:
    """Compute HMAC(AUTH_CSRF_KEY, sid) delivered in /v2/auth/session (AUTH-11)."""
    return hmac.new(csrf_key, str(sid).encode("utf-8"), hashlib.sha256).hexdigest()


def verify_csrf_token(sid: UUID, candidate: str, csrf_key: bytes) -> bool:
    """Constant-time validation of X-CSRF-Token against `sid`."""
    expected = compute_csrf_token(sid, csrf_key)
    return hmac.compare_digest(expected, candidate)


def _derive_aes_key(cookie_key: bytes) -> bytes:
    if len(cookie_key) in {16, 24, 32}:
        return cookie_key
    return hashlib.sha256(cookie_key).digest()


def seal_oauth_state(payload: Mapping[str, Any], cookie_key: bytes) -> str:
    """Encrypt and authenticate OAuth PKCE/state/nonce payload with AES-GCM (AUTH-09)."""
    key = _derive_aes_key(cookie_key)
    nonce = secrets.token_bytes(12)
    plaintext = json.dumps(dict(payload), separators=(",", ":")).encode("utf-8")
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, _OAUTH_AAD)
    return base64.urlsafe_b64encode(nonce + ciphertext).rstrip(b"=").decode("ascii")


def unseal_oauth_state(token: str, cookie_key: bytes, *, now_ts: int) -> dict[str, Any]:
    """Decrypt and validate AES-GCM OAuth cookie state."""
    key = _derive_aes_key(cookie_key)
    try:
        padded = token + "=" * ((-len(token)) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        if len(raw) <= 12:
            raise ValueError("Truncated cookie")
        nonce, ciphertext = raw[:12], raw[12:]
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, _OAUTH_AAD)
        data = json.loads(plaintext.decode("utf-8"))
    except (ValueError, InvalidTag, UnicodeDecodeError) as exc:
        raise AppError(400, "INVALID_REQUEST", "Estado OAuth inválido.") from exc

    if not isinstance(data, dict) or int(data.get("exp", 0)) < now_ts:
        raise AppError(400, "INVALID_REQUEST", "Estado OAuth expirado.")
    return data
