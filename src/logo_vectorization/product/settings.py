"""Validated environment settings for the product API and worker."""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_TYPE = Literal["dev", "test", "preview", "staging", "prod"]
_AUTH_MODE_TYPE = Literal["local", "accounts"]
_SIGNUP_MODE_TYPE = Literal["open", "invite", "closed"]
_MAIL_PROVIDER_TYPE = Literal["console", "resend"]
_STORAGE_BACKEND_TYPE = Literal["memory", "fs", "s3"]

_HEX_RE = re.compile(r"^[0-9a-fA-F]+$")
_B64_RE = re.compile(r"^[A-Za-z0-9+/_-]+={0,2}$")
_HOST_RE = re.compile(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?")

_DEV_JWT_KEY_SECRET = b"dev-only-jwt-signing-key-32bytes"
_DEV_TOKEN_PEPPER = b"dev-only-token-pepper-key-32byte"
_DEV_CSRF_KEY = b"dev-only-csrf-hmac-key-32-bytes!"
_DEV_COOKIE_KEY = b"dev-only-aesgcm-cookie-key-32byt"
_DEV_OBSERVABILITY_KEY = b"dev-only-observability-hmac-32by"


def decode_secret_bytes(raw: str) -> bytes:
    """Decode a secret provided as hex, base64/urlsafe-base64, or UTF-8 text."""
    if not raw:
        return b""
    if len(raw) >= 2 and len(raw) % 2 == 0 and _HEX_RE.fullmatch(raw) is not None:
        return bytes.fromhex(raw)
    if _B64_RE.fullmatch(raw) is not None and ("=" in raw or len(raw) >= 43):
        padded = raw + "=" * ((-len(raw)) % 4)
        try:
            if "-" in raw or "_" in raw:
                return base64.urlsafe_b64decode(padded.encode("ascii"))
            return base64.b64decode(padded.encode("ascii"), validate=True)
        except ValueError:
            pass
    return raw.encode("utf-8")


def _parse_string_list(raw: str | list[str] | tuple[str, ...]) -> tuple[str, ...]:
    if isinstance(raw, (list, tuple)):
        return tuple(item.strip() for item in raw if str(item).strip())
    text = raw.strip()
    if not text:
        return ()
    if text.startswith("["):
        parsed = json.loads(text)
        if not isinstance(parsed, list) or not all(
            isinstance(item, str) for item in parsed
        ):
            raise ValueError("Expected a JSON array of strings.")
        return tuple(item.strip() for item in parsed if item.strip())
    return tuple(item.strip() for item in text.split(",") if item.strip())


def _is_canonical_origin(origin: str) -> bool:
    parts = urlsplit(origin)
    if parts.scheme not in {"http", "https"}:
        return False
    if parts.hostname is None or _HOST_RE.fullmatch(parts.hostname) is None:
        return False
    if parts.path not in {"", "/"} and parts.path != "":
        return False
    if (
        parts.path == "/"
        or parts.query
        or parts.fragment
        or parts.username
        or parts.password
    ):
        return False
    default_port = 443 if parts.scheme == "https" else 80
    if parts.port == 0 or parts.port == default_port:
        return False
    expected = f"{parts.scheme}://{parts.hostname}" + (
        f":{parts.port}" if parts.port else ""
    )
    return origin == expected


class JwtKeyConfig(BaseModel):
    """One HS256 signing/verification key in the key ring."""

    model_config = ConfigDict(frozen=True)

    kid: str = Field(min_length=1, max_length=64)
    secret: bytes

    @classmethod
    def from_raw(cls, kid: str, secret_raw: str) -> JwtKeyConfig:
        return cls(kid=kid, secret=decode_secret_bytes(secret_raw))


class DbSettings(BaseModel):
    """Database pool configuration."""

    model_config = ConfigDict(frozen=True)

    url: str | None
    pool_min: int
    pool_max: int


class AuthSettings(BaseModel):
    """Authentication, token, OIDC, and signup policy configuration."""

    model_config = ConfigDict(frozen=True)

    mode: _AUTH_MODE_TYPE
    issuer: str
    audience: str
    jwt_keys: tuple[JwtKeyConfig, ...]
    token_pepper: bytes
    csrf_key: bytes
    cookie_key: bytes
    google_client_id: str | None
    google_client_secret: str | None
    google_discovery_url: str
    signup_mode: _SIGNUP_MODE_TYPE
    invite_codes: frozenset[str]
    block_disposable: bool
    terms_version: str


class StorageSettings(BaseModel):
    """Blob storage backend configuration."""

    model_config = ConfigDict(frozen=True)

    backend: _STORAGE_BACKEND_TYPE
    bucket: str | None = None
    endpoint: str | None = None
    region: str = "auto"
    access_key: str | None = None
    secret_key: str | None = None
    fs_root: Path | None = None
    public_endpoint: str | None = None


class MailSettings(BaseModel):
    """Transactional mail configuration."""

    model_config = ConfigDict(frozen=True)

    provider: _MAIL_PROVIDER_TYPE
    from_address: str
    console_dir: Path | None
    resend_api_key: str | None


class LimitsSettings(BaseModel):
    """Upload, document, and processing budget limits."""

    model_config = ConfigDict(frozen=True)

    max_input_bytes: int
    max_pages: int
    max_pixels: int


class ObservabilitySettings(BaseModel):
    """Structured logging and telemetry configuration."""

    model_config = ConfigDict(frozen=True)

    hmac_key: bytes
    log_level: str


def _parse_jwt_keys(raw: str | list[dict[str, Any]] | None) -> list[JwtKeyConfig]:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return []
    data: Any = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(data, list) or not data:
        raise ValueError(
            "AUTH_JWT_KEYS must be a non-empty JSON array of {kid, secret}."
        )
    keys: list[JwtKeyConfig] = []
    seen_kids: set[str] = set()
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("Each entry in AUTH_JWT_KEYS must be an object.")
        kid = item.get("kid")
        secret = item.get("secret")
        if not isinstance(kid, str) or not kid.strip():
            raise ValueError("Each AUTH_JWT_KEYS entry requires a non-empty 'kid'.")
        if not isinstance(secret, str) or not secret:
            raise ValueError("Each AUTH_JWT_KEYS entry requires a 'secret' string.")
        if kid in seen_kids:
            raise ValueError(f"Duplicate JWT kid {kid!r} in AUTH_JWT_KEYS.")
        seen_kids.add(kid)
        keys.append(JwtKeyConfig.from_raw(kid.strip(), secret))
    return keys


class ProductSettings(BaseSettings):
    """Runtime settings loaded from process environment variables."""

    model_config = SettingsConfigDict(
        env_file=None,
        extra="ignore",
        populate_by_name=True,
    )

    env: _ENV_TYPE = Field(default="dev", alias="ENV")
    database_url: str | None = Field(default=None, alias="DATABASE_URL")
    public_origin: str | None = Field(default=None, alias="VECTORIZATION_PUBLIC_ORIGIN")
    access_key: str | None = Field(default=None, alias="VECTORIZATION_ACCESS_KEY")
    vercel_url: str | None = Field(default=None, alias="VERCEL_URL")
    db_pool_min: int = Field(default=1, ge=1, alias="DB_POOL_MIN")
    db_pool_max: int = Field(default=10, ge=1, alias="DB_POOL_MAX")

    auth_mode: _AUTH_MODE_TYPE = Field(default="local", alias="AUTH_MODE")
    auth_issuer: str = Field(default="https://api.vetoriza.app", alias="AUTH_ISSUER")
    auth_audience: str = Field(default="vetoriza-api", alias="AUTH_AUDIENCE")
    auth_jwt_keys_raw: str | list[dict[str, Any]] | None = Field(
        default=None, alias="AUTH_JWT_KEYS"
    )
    auth_token_pepper_raw: str | None = Field(default=None, alias="AUTH_TOKEN_PEPPER")
    auth_csrf_key_raw: str | None = Field(default=None, alias="AUTH_CSRF_KEY")
    auth_cookie_key_raw: str | None = Field(default=None, alias="AUTH_COOKIE_KEY")

    app_origins_raw: str | list[str] | tuple[str, ...] = Field(
        default="", alias="APP_ORIGINS"
    )
    app_origin_regex: str | None = Field(default=None, alias="APP_ORIGIN_REGEX")
    frontend_base_url: str | None = Field(default=None, alias="FRONTEND_BASE_URL")

    google_client_id: str | None = Field(default=None, alias="GOOGLE_CLIENT_ID")
    google_client_secret: str | None = Field(default=None, alias="GOOGLE_CLIENT_SECRET")
    google_discovery_url: str = Field(
        default="https://accounts.google.com/.well-known/openid-configuration",
        alias="GOOGLE_DISCOVERY_URL",
    )

    signup_mode: _SIGNUP_MODE_TYPE = Field(default="open", alias="SIGNUP_MODE")
    signup_invite_codes_raw: str | list[str] = Field(
        default="", alias="SIGNUP_INVITE_CODES"
    )
    signup_block_disposable: bool = Field(default=True, alias="SIGNUP_BLOCK_DISPOSABLE")
    terms_version: str = Field(default="2026-12", alias="TERMS_VERSION")

    mail_provider: _MAIL_PROVIDER_TYPE = Field(default="console", alias="MAIL_PROVIDER")
    mail_from: str = Field(
        default="Vetoriza <no-reply@vetoriza.app>", alias="MAIL_FROM"
    )
    mail_console_dir: str | None = Field(default=None, alias="MAIL_CONSOLE_DIR")
    resend_api_key: str | None = Field(default=None, alias="RESEND_API_KEY")

    storage_backend: _STORAGE_BACKEND_TYPE = Field(
        default="memory", alias="STORAGE_BACKEND"
    )
    storage_bucket: str | None = Field(default=None, alias="STORAGE_BUCKET")
    storage_endpoint: str | None = Field(default=None, alias="STORAGE_ENDPOINT")
    storage_region: str = Field(default="auto", alias="STORAGE_REGION")
    storage_access_key: str | None = Field(default=None, alias="STORAGE_ACCESS_KEY")
    storage_secret_key: str | None = Field(default=None, alias="STORAGE_SECRET_KEY")
    storage_fs_root: str | None = Field(default=None, alias="STORAGE_FS_ROOT")
    storage_public_endpoint: str | None = Field(
        default=None, alias="STORAGE_PUBLIC_ENDPOINT"
    )

    limits_max_input_bytes: int = Field(
        default=25 * 1024 * 1024, ge=1, alias="LIMITS_MAX_INPUT_BYTES"
    )
    limits_max_pages: int = Field(default=20, ge=1, alias="LIMITS_MAX_PAGES")
    limits_max_pixels: int = Field(default=25_000_000, ge=1, alias="LIMITS_MAX_PIXELS")

    observability_hmac_key_raw: str | None = Field(
        default=None, alias="OBSERVABILITY_HMAC_KEY"
    )
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    @model_validator(mode="after")
    def _validate_settings(self) -> Self:
        if self.db_pool_max < self.db_pool_min:
            raise ValueError(
                "DB_POOL_MAX must be greater than or equal to DB_POOL_MIN."
            )

        parsed_origins = _parse_string_list(self.app_origins_raw)
        for origin in parsed_origins:
            if "*" in origin:
                raise ValueError("APP_ORIGINS must not contain wildcards.")
            if not _is_canonical_origin(origin):
                raise ValueError(
                    f"APP_ORIGINS entry {origin!r} must be a canonical origin (scheme://host[:port])."
                )

        if self.app_origin_regex:
            try:
                re.compile(self.app_origin_regex)
            except re.error as exc:
                raise ValueError(f"Invalid APP_ORIGIN_REGEX: {exc}") from exc

        parsed_jwt_keys = _parse_jwt_keys(self.auth_jwt_keys_raw)

        if self.env == "prod":
            if self.auth_mode == "local":
                raise ValueError("AUTH_MODE=local is forbidden when ENV=prod.")
            if self.storage_backend == "memory":
                raise ValueError("STORAGE_BACKEND=memory is forbidden when ENV=prod.")
            if not parsed_origins:
                raise ValueError("APP_ORIGINS is required when ENV=prod.")
            for origin in parsed_origins:
                if origin.startswith("http://"):
                    raise ValueError(
                        "APP_ORIGINS must use https:// (http:// is forbidden when ENV=prod)."
                    )
            if not parsed_jwt_keys:
                raise ValueError("AUTH_JWT_KEYS is required when ENV=prod.")
            for key in parsed_jwt_keys:
                if len(key.secret) < 32:
                    raise ValueError(
                        f"JWT key {key.kid!r} must be at least 32 bytes when ENV=prod."
                    )
            for name, raw_val in (
                ("AUTH_TOKEN_PEPPER", self.auth_token_pepper_raw),
                ("AUTH_CSRF_KEY", self.auth_csrf_key_raw),
                ("AUTH_COOKIE_KEY", self.auth_cookie_key_raw),
                ("OBSERVABILITY_HMAC_KEY", self.observability_hmac_key_raw),
            ):
                if not raw_val or len(decode_secret_bytes(raw_val)) < 32:
                    raise ValueError(f"{name} must be at least 32 bytes when ENV=prod.")
            distinct_secrets = {
                decode_secret_bytes(self.auth_token_pepper_raw or ""),
                decode_secret_bytes(self.auth_csrf_key_raw or ""),
                decode_secret_bytes(self.auth_cookie_key_raw or ""),
            }
            if len(distinct_secrets) < 3:
                raise ValueError(
                    "AUTH_TOKEN_PEPPER, AUTH_CSRF_KEY, and AUTH_COOKIE_KEY must be distinct secrets."
                )
            if self.mail_provider == "resend" and not self.resend_api_key:
                raise ValueError(
                    "RESEND_API_KEY is required when MAIL_PROVIDER=resend in prod."
                )
        else:
            for key in parsed_jwt_keys:
                if len(key.secret) < 32:
                    raise ValueError(f"JWT key {key.kid!r} must be at least 32 bytes.")
            for name, raw_val in (
                ("AUTH_TOKEN_PEPPER", self.auth_token_pepper_raw),
                ("AUTH_CSRF_KEY", self.auth_csrf_key_raw),
                ("AUTH_COOKIE_KEY", self.auth_cookie_key_raw),
                ("OBSERVABILITY_HMAC_KEY", self.observability_hmac_key_raw),
            ):
                if raw_val is not None and len(decode_secret_bytes(raw_val)) < 32:
                    raise ValueError(f"{name} must be at least 32 bytes.")

        return self

    @property
    def hosted_origin(self) -> str | None:
        if self.public_origin:
            return self.public_origin
        if self.vercel_url:
            return f"https://{self.vercel_url}"
        return None

    @property
    def app_origins(self) -> tuple[str, ...]:
        parsed = _parse_string_list(self.app_origins_raw)
        if parsed:
            return parsed
        if self.env in {"dev", "test"}:
            return ("http://localhost:3000", "http://127.0.0.1:3000")
        return ()

    @property
    def effective_preview_origin_regex(self) -> str | None:
        """Preview regex allowlist is active ONLY when ENV=preview (AUTH-12)."""
        if self.env != "preview":
            return None
        return self.app_origin_regex

    @property
    def effective_frontend_url(self) -> str:
        if self.frontend_base_url:
            return self.frontend_base_url.rstrip("/")
        origins = self.app_origins
        if origins:
            return origins[0]
        if self.hosted_origin:
            return self.hosted_origin
        return "http://localhost:3000"

    @property
    def db(self) -> DbSettings:
        return DbSettings(
            url=self.database_url,
            pool_min=self.db_pool_min,
            pool_max=self.db_pool_max,
        )

    @property
    def auth(self) -> AuthSettings:
        jwt_keys = tuple(_parse_jwt_keys(self.auth_jwt_keys_raw))
        if not jwt_keys:
            jwt_keys = (JwtKeyConfig(kid="dev-2026-12", secret=_DEV_JWT_KEY_SECRET),)

        token_pepper = (
            decode_secret_bytes(self.auth_token_pepper_raw)
            if self.auth_token_pepper_raw
            else _DEV_TOKEN_PEPPER
        )
        csrf_key = (
            decode_secret_bytes(self.auth_csrf_key_raw)
            if self.auth_csrf_key_raw
            else _DEV_CSRF_KEY
        )
        cookie_key = (
            decode_secret_bytes(self.auth_cookie_key_raw)
            if self.auth_cookie_key_raw
            else _DEV_COOKIE_KEY
        )
        invite_codes = frozenset(_parse_string_list(self.signup_invite_codes_raw))
        return AuthSettings(
            mode=self.auth_mode,
            issuer=self.auth_issuer,
            audience=self.auth_audience,
            jwt_keys=jwt_keys,
            token_pepper=token_pepper,
            csrf_key=csrf_key,
            cookie_key=cookie_key,
            google_client_id=self.google_client_id,
            google_client_secret=self.google_client_secret,
            google_discovery_url=self.google_discovery_url,
            signup_mode=self.signup_mode,
            invite_codes=invite_codes,
            block_disposable=self.signup_block_disposable,
            terms_version=self.terms_version,
        )

    @property
    def storage(self) -> StorageSettings:
        return StorageSettings(
            backend=self.storage_backend,
            bucket=self.storage_bucket.strip() if self.storage_bucket else None,
            endpoint=self.storage_endpoint.strip().rstrip("/")
            if self.storage_endpoint
            else None,
            region=self.storage_region.strip() or "auto",
            access_key=self.storage_access_key,
            secret_key=self.storage_secret_key,
            fs_root=Path(self.storage_fs_root) if self.storage_fs_root else None,
            public_endpoint=self.storage_public_endpoint.strip().rstrip("/")
            if self.storage_public_endpoint
            else None,
        )

    @property
    def mail(self) -> MailSettings:
        return MailSettings(
            provider=self.mail_provider,
            from_address=self.mail_from,
            console_dir=Path(self.mail_console_dir) if self.mail_console_dir else None,
            resend_api_key=self.resend_api_key,
        )

    @property
    def limits(self) -> LimitsSettings:
        return LimitsSettings(
            max_input_bytes=self.limits_max_input_bytes,
            max_pages=self.limits_max_pages,
            max_pixels=self.limits_max_pixels,
        )

    @property
    def observability(self) -> ObservabilitySettings:
        hmac_key = (
            decode_secret_bytes(self.observability_hmac_key_raw)
            if self.observability_hmac_key_raw
            else _DEV_OBSERVABILITY_KEY
        )
        return ObservabilitySettings(
            hmac_key=hmac_key,
            log_level=self.log_level,
        )


def load_settings() -> ProductSettings:
    """Load product settings from the current process environment."""
    return ProductSettings()
