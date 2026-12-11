"""Google OIDC + PKCE authorization code flow and JWKS ID token validation (AUTH-09)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from jwt import InvalidTokenError, PyJWK

from ..platform.clock import Clock, SystemClock
from ..platform.errors import AppError

_ALLOWED_RETURN_TO_PREFIXES = ("/app",)
_DEFAULT_DISCOVERY_URL = "https://accounts.google.com/.well-known/openid-configuration"
_DEFAULT_ISSUERS = frozenset({"https://accounts.google.com", "accounts.google.com"})


@dataclass(frozen=True)
class GoogleIdentity:
    """Verified identity claims extracted from Google's OIDC id_token."""

    subject: str
    email: str
    email_verified: bool
    name: str


def validate_return_to(raw: str | None) -> str:
    """Restrict post-login redirect targets to safe relative /app routes (AUTH-09)."""
    if not raw:
        return "/app"
    candidate = raw.strip()
    if (
        not candidate.startswith("/")
        or candidate.startswith("//")
        or "://" in candidate
        or "\\" in candidate
        or "\n" in candidate
        or "\r" in candidate
        or "@" in candidate
    ):
        return "/app"
    path_only = candidate.split("?", 1)[0].split("#", 1)[0]
    if path_only == "/app" or path_only.startswith("/app/"):
        return candidate
    return "/app"


def generate_pkce_pair() -> tuple[str, str]:
    """Return (code_verifier, S256 code_challenge)."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


class GoogleOidcClient:
    """Server-side OIDC + PKCE + JWKS client for Google Sign-In."""

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        discovery_url: str = _DEFAULT_DISCOVERY_URL,
        http_transport: httpx.BaseTransport | None = None,
        clock: Clock | None = None,
        jwks_ttl_seconds: int = 3600,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._discovery_url = discovery_url
        self._http_transport = http_transport
        self._clock = clock or SystemClock()
        self._jwks_ttl_seconds = jwks_ttl_seconds
        self._lock = threading.Lock()
        self._discovery: dict[str, Any] | None = None
        self._discovery_expires_at = 0.0
        self._jwks_by_kid: dict[str, PyJWK] = {}
        self._jwks_expires_at = 0.0

    def _new_client(self) -> httpx.Client:
        return httpx.Client(timeout=10.0, transport=self._http_transport)

    def _get_discovery(self) -> dict[str, Any]:
        now = self._clock.monotonic()
        with self._lock:
            if self._discovery is not None and now < self._discovery_expires_at:
                return self._discovery

        with self._new_client() as client:
            resp = client.get(self._discovery_url)
            resp.raise_for_status()
            doc = resp.json()

        if not isinstance(doc, dict):
            raise AppError(502, "OAUTH_ERROR", "Invalid OIDC discovery document.")

        with self._lock:
            self._discovery = doc
            self._discovery_expires_at = (
                self._clock.monotonic() + self._jwks_ttl_seconds
            )
        return doc

    def _get_jwk(self, jwks_uri: str, kid: str) -> PyJWK | None:
        now = self._clock.monotonic()
        with self._lock:
            if now < self._jwks_expires_at and kid in self._jwks_by_kid:
                return self._jwks_by_kid[kid]

        with self._new_client() as client:
            resp = client.get(jwks_uri)
            resp.raise_for_status()
            jwks_payload = resp.json()

        keys_list = (
            jwks_payload.get("keys", []) if isinstance(jwks_payload, dict) else []
        )
        parsed: dict[str, PyJWK] = {}
        for jwk_dict in keys_list:
            if isinstance(jwk_dict, dict) and isinstance(jwk_dict.get("kid"), str):
                parsed[jwk_dict["kid"]] = PyJWK.from_dict(jwk_dict)

        with self._lock:
            self._jwks_by_kid = parsed
            self._jwks_expires_at = self._clock.monotonic() + self._jwks_ttl_seconds
        return parsed.get(kid)

    def build_authorization_url(
        self,
        *,
        redirect_uri: str,
        state: str,
        nonce: str,
        code_challenge: str,
    ) -> str:
        discovery = self._get_discovery()
        auth_endpoint = str(discovery["authorization_endpoint"])
        query = urlencode(
            {
                "client_id": self._client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": "openid email profile",
                "state": state,
                "nonce": nonce,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
            }
        )
        separator = "&" if "?" in auth_endpoint else "?"
        return f"{auth_endpoint}{separator}{query}"

    def exchange_and_verify(
        self,
        *,
        code: str,
        redirect_uri: str,
        code_verifier: str,
        expected_nonce: str,
    ) -> GoogleIdentity:
        discovery = self._get_discovery()
        token_endpoint = str(discovery["token_endpoint"])
        jwks_uri = str(discovery["jwks_uri"])
        issuer = discovery.get("issuer")
        allowed_issuers = set(_DEFAULT_ISSUERS)
        if isinstance(issuer, str) and issuer:
            allowed_issuers.add(issuer)

        with self._new_client() as client:
            token_resp = client.post(
                token_endpoint,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "code_verifier": code_verifier,
                    "redirect_uri": redirect_uri,
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                },
            )
            if token_resp.status_code >= 400:
                raise AppError(
                    401, "INVALID_CREDENTIALS", "Google token exchange failed."
                )
            token_data = token_resp.json()

        id_token = token_data.get("id_token") if isinstance(token_data, dict) else None
        if not isinstance(id_token, str) or not id_token:
            raise AppError(401, "INVALID_CREDENTIALS", "Missing id_token from Google.")

        try:
            header = jwt.get_unverified_header(id_token)
        except InvalidTokenError as exc:
            raise AppError(
                401, "INVALID_CREDENTIALS", "Malformed Google id_token."
            ) from exc

        alg = header.get("alg")
        kid = header.get("kid")
        if (
            alg not in {"RS256", "ES256", "EdDSA"}
            or not isinstance(kid, str)
            or not kid
        ):
            raise AppError(
                401, "INVALID_CREDENTIALS", "Unsupported Google id_token header."
            )

        jwk = self._get_jwk(jwks_uri, kid)
        if jwk is None:
            raise AppError(401, "INVALID_CREDENTIALS", "Unknown Google signing key.")

        try:
            claims: dict[str, Any] = jwt.decode(
                id_token,
                jwk.key,
                algorithms=[alg],
                audience=self._client_id,
                options={
                    "require": ["iss", "aud", "sub", "exp", "nonce"],
                    "verify_exp": False,
                    "verify_nbf": False,
                },
            )
        except InvalidTokenError as exc:
            raise AppError(
                401, "INVALID_CREDENTIALS", "Invalid Google id_token signature."
            ) from exc

        if claims.get("iss") not in allowed_issuers:
            raise AppError(
                401, "INVALID_CREDENTIALS", "Invalid Google id_token issuer."
            )

        now_ts = self._clock.now().timestamp()
        exp = claims.get("exp")
        if not isinstance(exp, (int, float)) or now_ts > float(exp) + 30:
            raise AppError(401, "INVALID_CREDENTIALS", "Expired Google id_token.")

        nonce = claims.get("nonce")
        if not isinstance(nonce, str) or not hmac.compare_digest(nonce, expected_nonce):
            raise AppError(401, "INVALID_CREDENTIALS", "Mismatched Google OIDC nonce.")

        if claims.get("email_verified") is not True:
            raise AppError(401, "EMAIL_NOT_VERIFIED", "Google email is not verified.")

        subject = claims.get("sub")
        email = claims.get("email")
        if (
            not isinstance(subject, str)
            or not subject
            or not isinstance(email, str)
            or not email
        ):
            raise AppError(
                401, "INVALID_CREDENTIALS", "Incomplete Google identity claims."
            )

        name = claims.get("name")
        return GoogleIdentity(
            subject=subject,
            email=email.strip().lower(),
            email_verified=True,
            name=name.strip() if isinstance(name, str) else "",
        )
