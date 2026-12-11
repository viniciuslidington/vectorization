"""Identity domain service implementing AUTH-02..17 and LCH-03..04."""

from __future__ import annotations

import json
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from io import BytesIO
from typing import Annotated, Any
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import Depends, Request

from ..platform.clock import Clock, SystemClock
from ..platform.db import DatabasePool, ip_prefix_from_str
from ..platform.errors import AppError
from ..platform.ids import IdGenerator, Uuid7Generator
from ..platform.observability import pseudonymize_user_id
from ..platform.outbox import enqueue_outbox_event
from ..platform.ratelimit import RateLimiter
from ..settings import AuthSettings, ProductSettings
from .google import GoogleOidcClient, generate_pkce_pair, validate_return_to
from .models import (
    DeviceSessionListView,
    DeviceSessionView,
    MeView,
    SessionUserView,
    SessionView,
    User,
)
from .passwords import (
    hash_password,
    is_disposable_email,
    normalize_and_validate_email,
    validate_password,
    verify_password,
)
from .repository import (
    EmailAlreadyExistsError,
    IdentityRepository,
    UserAuthState,
    UserRow,
)
from .tokens import (
    AccessTokenCodec,
    SigningKey,
    compute_csrf_token,
    email_lookup_hash,
    generate_opaque_token,
    hash_opaque_token,
    seal_oauth_state,
    unseal_oauth_state,
    verify_csrf_token,
)

LOCAL_DEV_USER_ID = UUID("00000000-0000-7000-8000-000000000001")
LOCAL_DEV_SESSION_ID = UUID("00000000-0000-7000-8000-000000000002")

REFRESH_IDLE_TTL = timedelta(days=30)
REFRESH_ABSOLUTE_TTL = timedelta(days=90)
REFRESH_REUSE_GRACE = timedelta(seconds=20)
VERIFY_EMAIL_TTL = timedelta(hours=24)
RESET_PASSWORD_TTL = timedelta(hours=1)
DELETION_GRACE_TTL = timedelta(days=30)
TOKEN_VERSION_CACHE_TTL = 30.0


@dataclass(frozen=True)
class AuthTokensResult:
    """Tokens issued upon registration, login, password reset, or OAuth callback."""

    user: User
    access_token: str
    refresh_token: str
    csrf_token: str


@dataclass(frozen=True)
class RefreshResult:
    """Result of rotating or grace-reissuing a refresh token."""

    access_token: str
    refresh_token: str | None


@dataclass(frozen=True)
class OAuthStartResult:
    """Redirect URL and sealed state cookie for Google OIDC start."""

    authorization_url: str
    sealed_cookie: str


@dataclass(frozen=True)
class OAuthCallbackResult:
    """Outcome of Google OIDC callback: redirect target + optional session tokens."""

    redirect_to: str
    tokens: AuthTokensResult | None


class _UserAuthStateCache:
    """In-process 30-second cache for `(token_version, email_verified, status)` (AUTH-04)."""

    def __init__(
        self, clock: Clock, ttl_seconds: float = TOKEN_VERSION_CACHE_TTL
    ) -> None:
        self._clock = clock
        self._ttl = ttl_seconds
        self._lock = threading.Lock()
        self._entries: dict[UUID, tuple[UserAuthState, float]] = {}

    def get(self, user_id: UUID) -> UserAuthState | None:
        now = self._clock.monotonic()
        with self._lock:
            entry = self._entries.get(user_id)
            if entry is None:
                return None
            state, expires_at = entry
            if now >= expires_at:
                del self._entries[user_id]
                return None
            return state

    def set(self, user_id: UUID, state: UserAuthState) -> None:
        expires_at = self._clock.monotonic() + self._ttl
        with self._lock:
            self._entries[user_id] = (state, expires_at)

    def invalidate(self, user_id: UUID) -> None:
        with self._lock:
            self._entries.pop(user_id, None)


def _summarize_user_agent(user_agent: str) -> str:
    cleaned = " ".join(user_agent.split())
    return cleaned[:120]


class IdentityService:
    """Coordinates authentication, session lifecycle, OIDC linking, and account controls."""

    def __init__(
        self,
        *,
        db: DatabasePool,
        settings: ProductSettings,
        rate_limiter: RateLimiter,
        clock: Clock | None = None,
        id_gen: IdGenerator | None = None,
        google_client: GoogleOidcClient | None = None,
        observability_hmac_key: bytes | None = None,
        library_export_collector: Callable[[UUID], dict[str, Any]] | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._auth: AuthSettings = settings.auth
        self._rate_limiter = rate_limiter
        self._clock = clock or SystemClock()
        self._ids = id_gen or Uuid7Generator(self._clock)
        self._repo = IdentityRepository()
        self._user_cache = _UserAuthStateCache(self._clock)
        self._jwt = AccessTokenCodec(
            [SigningKey(kid=k.kid, secret=k.secret) for k in self._auth.jwt_keys],
            issuer=self._auth.issuer,
            audience=self._auth.audience,
            clock=self._clock,
        )
        self._google = google_client
        if (
            self._google is None
            and self._auth.google_client_id
            and self._auth.google_client_secret
        ):
            self._google = GoogleOidcClient(
                client_id=self._auth.google_client_id,
                client_secret=self._auth.google_client_secret,
                discovery_url=self._auth.google_discovery_url,
                clock=self._clock,
            )
        self._obs_hmac_key = (
            observability_hmac_key
            if observability_hmac_key is not None
            else settings.observability.hmac_key
        )
        self._library_export_collector = library_export_collector

    @property
    def auth_mode(self) -> str:
        return self._auth.mode

    def pseudonym(self, user_id: UUID) -> str:
        return pseudonymize_user_id(user_id, self._obs_hmac_key)

    def local_user(self) -> User:
        return User(
            id=LOCAL_DEV_USER_ID,
            email_verified=True,
            token_version=0,
            status="active",
            sid=LOCAL_DEV_SESSION_ID,
        )

    def local_csrf_token(self) -> str:
        return compute_csrf_token(LOCAL_DEV_SESSION_ID, self._auth.csrf_key)

    def csrf_for_sid(self, sid: UUID) -> str:
        return compute_csrf_token(sid, self._auth.csrf_key)

    def verify_csrf(self, sid: UUID, candidate: str) -> None:
        if not candidate or not verify_csrf_token(sid, candidate, self._auth.csrf_key):
            raise AppError(403, "CSRF_REJECTED", "Token CSRF inválido.")

    def authenticate_access_token(self, token: str) -> User:
        claims = self._jwt.verify(token)
        cached = self._user_cache.get(claims.user_id)
        if cached is None:
            with self._db.connect() as conn:
                cached = self._repo.get_user_auth_state(conn, claims.user_id)
            if cached is not None:
                self._user_cache.set(claims.user_id, cached)

        if cached is None or cached.status != "active":
            raise AppError(401, "SESSION_REVOKED", "Sessão inválida ou encerrada.")
        if claims.token_version != cached.token_version:
            raise AppError(401, "SESSION_REVOKED", "Sessão revogada.")

        return User(
            id=claims.user_id,
            email_verified=cached.email_verified,
            token_version=cached.token_version,
            status=cached.status,
            sid=claims.sid,
        )

    def ensure_fresh_verified_user(self, user: User) -> User:
        """Re-check email_verified directly against the DB if the cached flag is False."""
        if self._auth.mode == "local":
            return self.local_user()
        if user.email_verified:
            return user
        with self._db.connect() as conn:
            fresh = self._repo.get_user_auth_state(conn, user.id)
        if fresh is None or fresh.status != "active":
            raise AppError(401, "SESSION_REVOKED", "Sessão inválida.")
        self._user_cache.set(user.id, fresh)
        if not fresh.email_verified:
            raise AppError(
                403,
                "EMAIL_NOT_VERIFIED",
                "Confirme seu email para utilizar este recurso.",
            )
        return User(
            id=user.id,
            email_verified=True,
            token_version=fresh.token_version,
            status=fresh.status,
            sid=user.sid,
        )

    def _require_active_session_in_db(self, user: User) -> UUID:
        if self._auth.mode == "local":
            return LOCAL_DEV_SESSION_ID
        if user.sid is None:
            raise AppError(401, "AUTH_REQUIRED", "Sessão inválida.")
        now = self._clock.now()
        with self._db.connect() as conn:
            session = self._repo.get_session_by_id(conn, user.sid)
        if (
            session is None
            or session.user_id != user.id
            or session.revoked_at is not None
            or session.idle_expires_at <= now
            or session.absolute_expires_at <= now
        ):
            raise AppError(401, "SESSION_REVOKED", "Sessão revogada ou expirada.")
        return user.sid

    def get_session_view(self, access_token: str | None) -> SessionView:
        if self._auth.mode == "local":
            local_u = self.local_user()
            return SessionView(
                authenticated=True,
                user=SessionUserView(
                    id=local_u.id,
                    email="dev@localhost",
                    display_name="Desenvolvedor Local",
                    email_verified=True,
                    has_password=False,
                    providers=(),
                ),
                csrf_token=self.local_csrf_token(),
            )
        if not access_token:
            return SessionView(authenticated=False, user=None, csrf_token="")
        try:
            user = self.authenticate_access_token(access_token)
        except AppError:
            return SessionView(authenticated=False, user=None, csrf_token="")

        with self._db.connect() as conn:
            row = self._repo.get_user_by_id(conn, user.id)
            if row is None or row.status != "active":
                return SessionView(authenticated=False, user=None, csrf_token="")
            providers = self._repo.list_user_providers(conn, user.id)
        assert user.sid is not None
        return SessionView(
            authenticated=True,
            user=SessionUserView(
                id=row.id,
                email=row.email,
                display_name=row.display_name,
                email_verified=row.email_verified_at is not None,
                has_password=row.password_hash is not None,
                providers=providers,
            ),
            csrf_token=self.csrf_for_sid(user.sid),
        )

    def register(
        self,
        *,
        email: str,
        password: str,
        display_name: str = "",
        invite_code: str | None = None,
        terms_accepted: bool = True,
        terms_version: str | None = None,
        client_ip: str | None = None,
        user_agent: str = "",
    ) -> AuthTokensResult:
        if not terms_accepted:
            raise AppError(
                422,
                "INVALID_REQUEST",
                "Você precisa aceitar os Termos de Uso e a Política de Privacidade.",
            )
        if self._auth.signup_mode == "closed":
            raise AppError(
                403, "SIGNUP_CLOSED", "Novos cadastros estão temporariamente fechados."
            )
        if self._auth.signup_mode == "invite":
            if not invite_code or invite_code.strip() not in self._auth.invite_codes:
                raise AppError(
                    403,
                    "INVITE_REQUIRED",
                    "Cadastro restrito a convidados com código válido.",
                )

        ip_prefix = ip_prefix_from_str(client_ip)
        ip_key = f"signup:ip:{ip_prefix or 'unknown'}"
        rl = self._rate_limiter.consume(ip_key, limit=5, window_seconds=3600)
        if not rl.allowed:
            raise AppError(
                429,
                "RATE_LIMITED",
                "Muitas tentativas de cadastro. Tente novamente mais tarde.",
                headers={"Retry-After": str(rl.retry_after_seconds)},
            )

        normalized_email = normalize_and_validate_email(email)
        if self._auth.block_disposable and is_disposable_email(normalized_email):
            raise AppError(
                422,
                "DISPOSABLE_EMAIL",
                "Endereços de email descartáveis não são permitidos.",
            )
        validate_password(password)
        pw_hash = hash_password(password)
        clean_name = display_name.strip()[:120]
        resolved_terms_version = (
            terms_version.strip()[:64]
            if terms_version is not None and terms_version.strip()
            else self._auth.terms_version
        )
        now = self._clock.now()
        user_id = self._ids.new_id()
        sid = self._ids.new_id()
        family_id = self._ids.new_id()
        raw_refresh = generate_opaque_token()
        refresh_hash = hash_opaque_token(raw_refresh, self._auth.token_pepper)
        raw_verify = generate_opaque_token()
        verify_hash = hash_opaque_token(raw_verify, self._auth.token_pepper)
        verify_link = f"{self._settings.effective_frontend_url}/verificar-email?token={raw_verify}"

        duplicate_found = False
        with self._db.transaction() as conn:
            existing = self._repo.get_user_by_email(conn, normalized_email)
            if existing is not None:
                enqueue_outbox_event(
                    conn,
                    topic="email.send",
                    payload={
                        "template": "duplicate_signup",
                        "to": existing.email,
                        "data": {},
                    },
                    clock=self._clock,
                )
                duplicate_found = True
            else:
                try:
                    self._repo.create_user(
                        conn,
                        user_id=user_id,
                        email=normalized_email,
                        password_hash=pw_hash,
                        display_name=clean_name,
                        email_verified_at=None,
                        terms_version=resolved_terms_version,
                        accepted_at=now,
                        now=now,
                        last_login_at=now,
                    )
                except EmailAlreadyExistsError:
                    duplicate_found = True
                else:
                    self._repo.create_session(
                        conn,
                        sid=sid,
                        user_id=user_id,
                        family_id=family_id,
                        refresh_hash=refresh_hash,
                        now=now,
                        idle_expires_at=now + REFRESH_IDLE_TTL,
                        absolute_expires_at=now + REFRESH_ABSOLUTE_TTL,
                        user_agent=_summarize_user_agent(user_agent),
                        ip_prefix=ip_prefix,
                    )
                    self._repo.create_auth_token(
                        conn,
                        token_id=self._ids.new_id(),
                        user_id=user_id,
                        purpose="verify_email",
                        token_hash=verify_hash,
                        expires_at=now + VERIFY_EMAIL_TTL,
                        now=now,
                    )
                    enqueue_outbox_event(
                        conn,
                        topic="email.send",
                        payload={
                            "template": "verify_email",
                            "to": normalized_email,
                            "data": {"link": verify_link},
                        },
                        clock=self._clock,
                    )
                    self._repo.record_audit_event(
                        conn,
                        event_id=self._ids.new_id(),
                        user_id=user_id,
                        action="register",
                        at=now,
                        ip_prefix=ip_prefix,
                        meta={"terms_version": resolved_terms_version},
                    )

        if duplicate_found:
            raise AppError(
                409,
                "EMAIL_TAKEN",
                "Já existe uma conta com este email. Entre ou recupere a senha.",
            )

        self._user_cache.set(
            user_id,
            UserAuthState(token_version=0, email_verified=False, status="active"),
        )
        access_token = self._jwt.issue(
            user_id=user_id, sid=sid, token_version=0, email_verified=False
        )
        return AuthTokensResult(
            user=User(
                id=user_id,
                email_verified=False,
                token_version=0,
                status="active",
                sid=sid,
            ),
            access_token=access_token,
            refresh_token=raw_refresh,
            csrf_token=self.csrf_for_sid(sid),
        )

    def login(
        self,
        *,
        email: str,
        password: str,
        client_ip: str | None = None,
        user_agent: str = "",
    ) -> AuthTokensResult:
        ip_prefix = ip_prefix_from_str(client_ip)
        ip_key = f"login:ip:{ip_prefix or 'unknown'}"
        ip_rl = self._rate_limiter.consume(ip_key, limit=20, window_seconds=600)
        if not ip_rl.allowed:
            raise AppError(
                429,
                "RATE_LIMITED",
                "Muitas tentativas de entrada. Tente novamente em alguns minutos.",
                headers={"Retry-After": str(ip_rl.retry_after_seconds)},
            )

        normalized_email = email.strip().lower()
        email_hash = email_lookup_hash(normalized_email, self._auth.token_pepper)
        email_key = f"login:email:{email_hash}"
        email_rl = self._rate_limiter.peek(email_key, limit=5, window_seconds=900)
        if not email_rl.allowed:
            raise AppError(
                429,
                "RATE_LIMITED",
                "Muitas tentativas inválidas. Aguarde alguns minutos e tente novamente.",
                headers={"Retry-After": str(email_rl.retry_after_seconds)},
            )

        with self._db.connect() as conn:
            user_row = self._repo.get_user_by_email(conn, normalized_email)

        stored_hash = user_row.password_hash if user_row is not None else None
        verified, needs_rehash = verify_password(stored_hash, password)

        if not verified or user_row is None or user_row.status != "active":
            fail_rl = self._rate_limiter.consume(email_key, limit=5, window_seconds=900)
            if not fail_rl.allowed:
                raise AppError(
                    429,
                    "RATE_LIMITED",
                    "Muitas tentativas inválidas. Aguarde alguns minutos e tente novamente.",
                    headers={"Retry-After": str(fail_rl.retry_after_seconds)},
                )
            failures = 5 - fail_rl.remaining
            if failures >= 3:
                time.sleep(0.05 * failures)
            raise AppError(401, "INVALID_CREDENTIALS", "Email ou senha inválidos.")

        self._rate_limiter.reset(email_key)
        now = self._clock.now()
        sid = self._ids.new_id()
        family_id = self._ids.new_id()
        raw_refresh = generate_opaque_token()
        refresh_hash = hash_opaque_token(raw_refresh, self._auth.token_pepper)
        new_pw_hash = hash_password(password) if needs_rehash else None

        with self._db.transaction() as conn:
            if new_pw_hash is not None:
                self._repo.update_password_hash(conn, user_row.id, new_pw_hash, now)
            self._repo.update_last_login(conn, user_row.id, now)
            self._repo.create_session(
                conn,
                sid=sid,
                user_id=user_row.id,
                family_id=family_id,
                refresh_hash=refresh_hash,
                now=now,
                idle_expires_at=now + REFRESH_IDLE_TTL,
                absolute_expires_at=now + REFRESH_ABSOLUTE_TTL,
                user_agent=_summarize_user_agent(user_agent),
                ip_prefix=ip_prefix,
            )
            self._repo.record_audit_event(
                conn,
                event_id=self._ids.new_id(),
                user_id=user_row.id,
                action="login",
                at=now,
                ip_prefix=ip_prefix,
                meta={"method": "password"},
            )

        email_verified = user_row.email_verified_at is not None
        self._user_cache.set(
            user_row.id,
            UserAuthState(
                token_version=user_row.token_version,
                email_verified=email_verified,
                status=user_row.status,
            ),
        )
        access_token = self._jwt.issue(
            user_id=user_row.id,
            sid=sid,
            token_version=user_row.token_version,
            email_verified=email_verified,
        )
        return AuthTokensResult(
            user=User(
                id=user_row.id,
                email_verified=email_verified,
                token_version=user_row.token_version,
                status=user_row.status,
                sid=sid,
            ),
            access_token=access_token,
            refresh_token=raw_refresh,
            csrf_token=self.csrf_for_sid(sid),
        )

    def refresh(
        self,
        *,
        refresh_token: str | None,
        client_ip: str | None = None,
    ) -> RefreshResult:
        if not refresh_token:
            raise AppError(401, "AUTH_REQUIRED", "Sessão não encontrada.")

        ip_prefix = ip_prefix_from_str(client_ip)
        token_hash = hash_opaque_token(refresh_token, self._auth.token_pepper)
        now = self._clock.now()

        outcome_code = "unknown"
        retry_after = 0
        result_access: str | None = None
        result_refresh: str | None = None

        with self._db.transaction() as conn:
            session = self._repo.get_session_for_update_by_refresh_hash(
                conn, token_hash
            )
            if session is not None:
                rl = self._rate_limiter.consume(
                    f"refresh:sid:{session.id}", limit=60, window_seconds=3600
                )
                if not rl.allowed:
                    outcome_code = "rate_limited"
                    retry_after = rl.retry_after_seconds
                else:
                    user_row = self._repo.get_user_by_id(conn, session.user_id)
                    if (
                        user_row is None
                        or user_row.status != "active"
                        or session.revoked_at is not None
                        or session.idle_expires_at <= now
                        or session.absolute_expires_at <= now
                    ):
                        self._repo.revoke_session_by_id(
                            conn, session.id, now=now, reason="expired_or_revoked"
                        )
                        outcome_code = "revoked"
                    else:
                        new_raw = generate_opaque_token()
                        new_hash = hash_opaque_token(new_raw, self._auth.token_pepper)
                        new_idle = min(
                            now + REFRESH_IDLE_TTL, session.absolute_expires_at
                        )
                        self._repo.rotate_session_refresh(
                            conn,
                            sid=session.id,
                            old_refresh_hash=token_hash,
                            new_refresh_hash=new_hash,
                            now=now,
                            new_idle_expires_at=new_idle,
                        )
                        email_verified = user_row.email_verified_at is not None
                        self._user_cache.set(
                            user_row.id,
                            UserAuthState(
                                token_version=user_row.token_version,
                                email_verified=email_verified,
                                status=user_row.status,
                            ),
                        )
                        result_access = self._jwt.issue(
                            user_id=user_row.id,
                            sid=session.id,
                            token_version=user_row.token_version,
                            email_verified=email_verified,
                        )
                        result_refresh = new_raw
                        outcome_code = "rotated"
            else:
                prev_session = self._repo.get_session_for_update_by_previous_hash(
                    conn, token_hash
                )
                if prev_session is not None:
                    rl = self._rate_limiter.consume(
                        f"refresh:sid:{prev_session.id}", limit=60, window_seconds=3600
                    )
                    if not rl.allowed:
                        outcome_code = "rate_limited"
                        retry_after = rl.retry_after_seconds
                    else:
                        user_row = self._repo.get_user_by_id(conn, prev_session.user_id)
                        within_grace = (
                            prev_session.revoked_at is None
                            and prev_session.rotated_at is not None
                            and (now - prev_session.rotated_at) <= REFRESH_REUSE_GRACE
                            and prev_session.idle_expires_at > now
                            and prev_session.absolute_expires_at > now
                            and user_row is not None
                            and user_row.status == "active"
                        )
                        if within_grace:
                            assert user_row is not None
                            self._repo.touch_session_last_used(
                                conn, prev_session.id, now
                            )
                            email_verified = user_row.email_verified_at is not None
                            result_access = self._jwt.issue(
                                user_id=user_row.id,
                                sid=prev_session.id,
                                token_version=user_row.token_version,
                                email_verified=email_verified,
                            )
                            result_refresh = None
                            outcome_code = "grace"
                        else:
                            self._repo.revoke_family(
                                conn,
                                prev_session.family_id,
                                now=now,
                                reason="reuse_detected",
                            )
                            self._repo.record_audit_event(
                                conn,
                                event_id=self._ids.new_id(),
                                user_id=prev_session.user_id,
                                action="refresh_reuse_detected",
                                at=now,
                                ip_prefix=ip_prefix,
                                meta={"family_id": str(prev_session.family_id)},
                            )
                            outcome_code = "reuse_revoked"

        if outcome_code in {"rotated", "grace"}:
            assert result_access is not None
            return RefreshResult(
                access_token=result_access, refresh_token=result_refresh
            )
        if outcome_code == "rate_limited":
            raise AppError(
                429,
                "RATE_LIMITED",
                "Muitas renovações de sessão. Aguarde antes de tentar novamente.",
                headers={"Retry-After": str(retry_after)},
            )
        if outcome_code in {"revoked", "reuse_revoked"}:
            raise AppError(401, "SESSION_REVOKED", "Sessão revogada.")
        raise AppError(401, "AUTH_REQUIRED", "Sessão inválida.")

    def logout(self, *, refresh_token: str | None, sid: UUID | None = None) -> None:
        now = self._clock.now()
        with self._db.transaction() as conn:
            if sid is not None:
                self._repo.revoke_session_by_id(conn, sid, now=now, reason="logout")
            if refresh_token:
                token_hash = hash_opaque_token(refresh_token, self._auth.token_pepper)
                self._repo.revoke_session_by_refresh_or_previous_hash(
                    conn, token_hash, now=now, reason="logout"
                )

    def logout_all(self, *, user_id: UUID, client_ip: str | None = None) -> None:
        now = self._clock.now()
        ip_prefix = ip_prefix_from_str(client_ip)
        with self._db.transaction() as conn:
            self._repo.revoke_all_user_sessions(
                conn, user_id, now=now, reason="logout_all"
            )
            self._repo.bump_token_version(conn, user_id, now)
            self._repo.record_audit_event(
                conn,
                event_id=self._ids.new_id(),
                user_id=user_id,
                action="logout_all",
                at=now,
                ip_prefix=ip_prefix,
            )
        self._user_cache.invalidate(user_id)

    def list_sessions(
        self, *, user_id: UUID, current_sid: UUID | None
    ) -> DeviceSessionListView:
        now = self._clock.now()
        with self._db.connect() as conn:
            rows = self._repo.list_active_sessions(conn, user_id, now)
        items = tuple(
            DeviceSessionView(
                id=row.id,
                user_agent=_summarize_user_agent(row.user_agent),
                ip_prefix=row.ip_prefix,
                created_at=row.created_at,
                last_used_at=row.last_used_at,
                current=current_sid is not None and row.id == current_sid,
            )
            for row in rows
        )
        return DeviceSessionListView(items=items)

    def revoke_session(self, *, user_id: UUID, session_id: UUID) -> None:
        now = self._clock.now()
        with self._db.transaction() as conn:
            session = self._repo.get_session_by_id(conn, session_id)
            if session is None or session.user_id != user_id:
                raise AppError(404, "NOT_FOUND", "Sessão não encontrada.")
            self._repo.revoke_session_by_id(
                conn, session_id, now=now, reason="user_revoked"
            )

    def verify_email(self, *, token: str, client_ip: str | None = None) -> None:
        now = self._clock.now()
        ip_prefix = ip_prefix_from_str(client_ip)
        token_hash = hash_opaque_token(token, self._auth.token_pepper)
        with self._db.transaction() as conn:
            user_id = self._repo.consume_auth_token(
                conn, purpose="verify_email", token_hash=token_hash, now=now
            )
            if user_id is None:
                raise AppError(
                    422,
                    "INVALID_TOKEN",
                    "Link de verificação inválido ou expirado.",
                )
            self._repo.mark_email_verified(conn, user_id, now)
            self._repo.record_audit_event(
                conn,
                event_id=self._ids.new_id(),
                user_id=user_id,
                action="email_verified",
                at=now,
                ip_prefix=ip_prefix,
            )
        self._user_cache.invalidate(user_id)

    def resend_verification(self, *, user_id: UUID) -> None:
        rl = self._rate_limiter.consume(
            f"resend:user:{user_id}", limit=3, window_seconds=3600
        )
        if not rl.allowed:
            return
        now = self._clock.now()
        raw_token = generate_opaque_token()
        token_hash = hash_opaque_token(raw_token, self._auth.token_pepper)
        link = (
            f"{self._settings.effective_frontend_url}/verificar-email?token={raw_token}"
        )
        with self._db.transaction() as conn:
            user_row = self._repo.get_user_by_id(conn, user_id)
            if (
                user_row is None
                or user_row.status != "active"
                or user_row.email_verified_at is not None
            ):
                return
            self._repo.create_auth_token(
                conn,
                token_id=self._ids.new_id(),
                user_id=user_id,
                purpose="verify_email",
                token_hash=token_hash,
                expires_at=now + VERIFY_EMAIL_TTL,
                now=now,
            )
            enqueue_outbox_event(
                conn,
                topic="email.send",
                payload={
                    "template": "verify_email",
                    "to": user_row.email,
                    "data": {"link": link},
                },
                clock=self._clock,
            )

    def forgot_password(self, *, email: str, client_ip: str | None = None) -> None:
        normalized_email = email.strip().lower()
        if not normalized_email or "@" not in normalized_email:
            return
        email_hash = email_lookup_hash(normalized_email, self._auth.token_pepper)
        rl = self._rate_limiter.consume(
            f"forgot:email:{email_hash}", limit=3, window_seconds=3600
        )
        if not rl.allowed:
            return

        now = self._clock.now()
        ip_prefix = ip_prefix_from_str(client_ip)
        raw_token = generate_opaque_token()
        token_hash = hash_opaque_token(raw_token, self._auth.token_pepper)
        link = (
            f"{self._settings.effective_frontend_url}/redefinir-senha?token={raw_token}"
        )

        with self._db.transaction() as conn:
            user_row = self._repo.get_user_by_email(conn, normalized_email)
            if user_row is None or user_row.status != "active":
                return
            self._repo.create_auth_token(
                conn,
                token_id=self._ids.new_id(),
                user_id=user_row.id,
                purpose="reset_password",
                token_hash=token_hash,
                expires_at=now + RESET_PASSWORD_TTL,
                now=now,
            )
            enqueue_outbox_event(
                conn,
                topic="email.send",
                payload={
                    "template": "reset_password",
                    "to": user_row.email,
                    "data": {"link": link},
                },
                clock=self._clock,
            )
            self._repo.record_audit_event(
                conn,
                event_id=self._ids.new_id(),
                user_id=user_row.id,
                action="password_reset_requested",
                at=now,
                ip_prefix=ip_prefix,
            )

    def reset_password(
        self,
        *,
        token: str,
        new_password: str,
        client_ip: str | None = None,
        user_agent: str = "",
    ) -> AuthTokensResult:
        validate_password(new_password)
        pw_hash = hash_password(new_password)
        now = self._clock.now()
        ip_prefix = ip_prefix_from_str(client_ip)
        token_hash = hash_opaque_token(token, self._auth.token_pepper)
        sid = self._ids.new_id()
        family_id = self._ids.new_id()
        raw_refresh = generate_opaque_token()
        refresh_hash = hash_opaque_token(raw_refresh, self._auth.token_pepper)

        with self._db.transaction() as conn:
            user_id = self._repo.consume_auth_token(
                conn, purpose="reset_password", token_hash=token_hash, now=now
            )
            if user_id is None:
                raise AppError(
                    422,
                    "INVALID_TOKEN",
                    "Link de redefinição inválido ou expirado.",
                )
            user_row = self._repo.get_user_by_id(conn, user_id)
            if user_row is None or user_row.status != "active":
                raise AppError(
                    422,
                    "INVALID_TOKEN",
                    "Link de redefinição inválido ou expirado.",
                )
            new_version = self._repo.set_password_and_verify_and_bump(
                conn, user_id, pw_hash, now
            )
            self._repo.revoke_all_user_sessions(
                conn, user_id, now=now, reason="password_reset"
            )
            self._repo.create_session(
                conn,
                sid=sid,
                user_id=user_id,
                family_id=family_id,
                refresh_hash=refresh_hash,
                now=now,
                idle_expires_at=now + REFRESH_IDLE_TTL,
                absolute_expires_at=now + REFRESH_ABSOLUTE_TTL,
                user_agent=_summarize_user_agent(user_agent),
                ip_prefix=ip_prefix,
            )
            enqueue_outbox_event(
                conn,
                topic="email.send",
                payload={
                    "template": "password_changed",
                    "to": user_row.email,
                    "data": {},
                },
                clock=self._clock,
            )
            self._repo.record_audit_event(
                conn,
                event_id=self._ids.new_id(),
                user_id=user_id,
                action="password_reset",
                at=now,
                ip_prefix=ip_prefix,
            )

        self._user_cache.set(
            user_id,
            UserAuthState(
                token_version=new_version, email_verified=True, status="active"
            ),
        )
        access_token = self._jwt.issue(
            user_id=user_id,
            sid=sid,
            token_version=new_version,
            email_verified=True,
        )
        return AuthTokensResult(
            user=User(
                id=user_id,
                email_verified=True,
                token_version=new_version,
                status="active",
                sid=sid,
            ),
            access_token=access_token,
            refresh_token=raw_refresh,
            csrf_token=self.csrf_for_sid(sid),
        )

    def change_password(
        self,
        *,
        user: User,
        current_password: str,
        new_password: str,
        client_ip: str | None = None,
    ) -> str:
        current_sid = self._require_active_session_in_db(user)
        with self._db.connect() as conn:
            user_row = self._repo.get_user_by_id(conn, user.id)
        if user_row is None or user_row.status != "active":
            raise AppError(401, "SESSION_REVOKED", "Sessão inválida.")
        verified, _ = verify_password(user_row.password_hash, current_password)
        if not verified or user_row.password_hash is None:
            raise AppError(401, "INVALID_CREDENTIALS", "Senha atual incorreta.")

        validate_password(new_password)
        pw_hash = hash_password(new_password)
        now = self._clock.now()
        ip_prefix = ip_prefix_from_str(client_ip)

        with self._db.transaction() as conn:
            self._repo.update_password_hash(conn, user.id, pw_hash, now)
            new_version = self._repo.bump_token_version(conn, user.id, now)
            self._repo.revoke_all_user_sessions(
                conn,
                user.id,
                now=now,
                reason="password_changed",
                except_sid=current_sid,
            )
            enqueue_outbox_event(
                conn,
                topic="email.send",
                payload={
                    "template": "password_changed",
                    "to": user_row.email,
                    "data": {},
                },
                clock=self._clock,
            )
            self._repo.record_audit_event(
                conn,
                event_id=self._ids.new_id(),
                user_id=user.id,
                action="password_changed",
                at=now,
                ip_prefix=ip_prefix,
            )

        email_verified = user_row.email_verified_at is not None
        self._user_cache.set(
            user.id,
            UserAuthState(
                token_version=new_version,
                email_verified=email_verified,
                status="active",
            ),
        )
        return self._jwt.issue(
            user_id=user.id,
            sid=current_sid,
            token_version=new_version,
            email_verified=email_verified,
        )

    def start_google_oauth(
        self,
        *,
        callback_url: str,
        return_to: str | None = None,
    ) -> OAuthStartResult:
        if self._google is None:
            raise AppError(
                503, "OAUTH_UNAVAILABLE", "Login com Google não configurado."
            )

        safe_return_to = validate_return_to(return_to)
        state = secrets.token_urlsafe(24)
        nonce = secrets.token_urlsafe(24)
        code_verifier, code_challenge = generate_pkce_pair()
        exp = int(self._clock.now().timestamp()) + 600
        sealed = seal_oauth_state(
            {
                "state": state,
                "nonce": nonce,
                "code_verifier": code_verifier,
                "return_to": safe_return_to,
                "exp": exp,
            },
            self._auth.cookie_key,
        )
        auth_url = self._google.build_authorization_url(
            redirect_uri=callback_url,
            state=state,
            nonce=nonce,
            code_challenge=code_challenge,
        )
        return OAuthStartResult(authorization_url=auth_url, sealed_cookie=sealed)

    def finish_google_oauth(
        self,
        *,
        callback_url: str,
        code: str | None,
        state: str | None,
        sealed_cookie: str | None,
        client_ip: str | None = None,
        user_agent: str = "",
    ) -> OAuthCallbackResult:
        if self._google is None or not code or not state or not sealed_cookie:
            return OAuthCallbackResult(redirect_to="/entrar?erro=google", tokens=None)

        now = self._clock.now()
        try:
            cookie_data = unseal_oauth_state(
                sealed_cookie, self._auth.cookie_key, now_ts=int(now.timestamp())
            )
            expected_state = str(cookie_data["state"])
            expected_nonce = str(cookie_data["nonce"])
            code_verifier = str(cookie_data["code_verifier"])
            return_to = validate_return_to(str(cookie_data.get("return_to", "/app")))
            if not secrets.compare_digest(state, expected_state):
                return OAuthCallbackResult(
                    redirect_to="/entrar?erro=google", tokens=None
                )

            google_id = self._google.exchange_and_verify(
                code=code,
                redirect_uri=callback_url,
                code_verifier=code_verifier,
                expected_nonce=expected_nonce,
            )
        except (AppError, KeyError, ValueError, Exception):
            return OAuthCallbackResult(redirect_to="/entrar?erro=google", tokens=None)

        ip_prefix = ip_prefix_from_str(client_ip)
        sid = self._ids.new_id()
        family_id = self._ids.new_id()
        raw_refresh = generate_opaque_token()
        refresh_hash = hash_opaque_token(raw_refresh, self._auth.token_pepper)

        inactive_account = False
        resolved_user_id: UUID | None = None
        resolved_token_version = 0

        with self._db.transaction() as conn:
            linked_user_id = self._repo.get_oauth_account(
                conn, "google", google_id.subject
            )
            if linked_user_id is not None:
                # Row 1: (google, sub) already linked -> log into linked account.
                user_row = self._repo.get_user_by_id(conn, linked_user_id)
                if user_row is None or user_row.status != "active":
                    inactive_account = True
                else:
                    resolved_user_id = user_row.id
                    resolved_token_version = user_row.token_version
                    self._repo.update_last_login(conn, user_row.id, now)
                    self._repo.record_audit_event(
                        conn,
                        event_id=self._ids.new_id(),
                        user_id=user_row.id,
                        action="login",
                        at=now,
                        ip_prefix=ip_prefix,
                        meta={"method": "google"},
                    )
            else:
                existing = self._repo.get_user_by_email(conn, google_id.email)
                if existing is None:
                    # Row 2: no user with email -> create verified passwordless user & link.
                    new_uid = self._ids.new_id()
                    self._repo.create_user(
                        conn,
                        user_id=new_uid,
                        email=google_id.email,
                        password_hash=None,
                        display_name=google_id.name[:120],
                        email_verified_at=now,
                        terms_version=self._auth.terms_version,
                        accepted_at=now,
                        now=now,
                        last_login_at=now,
                    )
                    self._repo.create_oauth_account(
                        conn,
                        oauth_id=self._ids.new_id(),
                        user_id=new_uid,
                        provider="google",
                        subject=google_id.subject,
                        email_at_link=google_id.email,
                        now=now,
                    )
                    self._repo.record_audit_event(
                        conn,
                        event_id=self._ids.new_id(),
                        user_id=new_uid,
                        action="register",
                        at=now,
                        ip_prefix=ip_prefix,
                        meta={"method": "google"},
                    )
                    resolved_user_id = new_uid
                    resolved_token_version = 0
                elif existing.status != "active":
                    inactive_account = True
                elif existing.email_verified_at is not None:
                    # Row 3: verified user exists -> auto-link + audit oauth_linked.
                    self._repo.create_oauth_account(
                        conn,
                        oauth_id=self._ids.new_id(),
                        user_id=existing.id,
                        provider="google",
                        subject=google_id.subject,
                        email_at_link=google_id.email,
                        now=now,
                    )
                    self._repo.update_last_login(conn, existing.id, now)
                    enqueue_outbox_event(
                        conn,
                        topic="email.send",
                        payload={
                            "template": "oauth_linked",
                            "to": existing.email,
                            "data": {},
                        },
                        clock=self._clock,
                    )
                    self._repo.record_audit_event(
                        conn,
                        event_id=self._ids.new_id(),
                        user_id=existing.id,
                        action="oauth_linked",
                        at=now,
                        ip_prefix=ip_prefix,
                        meta={"provider": "google"},
                    )
                    resolved_user_id = existing.id
                    resolved_token_version = existing.token_version
                else:
                    # Row 4: unverified user exists -> link, verify email, clear password,
                    # revoke all existing sessions, bump token_version, notify by email.
                    self._repo.create_oauth_account(
                        conn,
                        oauth_id=self._ids.new_id(),
                        user_id=existing.id,
                        provider="google",
                        subject=google_id.subject,
                        email_at_link=google_id.email,
                        now=now,
                    )
                    new_ver = self._repo.clear_password_and_verify_and_bump(
                        conn, existing.id, now
                    )
                    self._repo.revoke_all_user_sessions(
                        conn, existing.id, now=now, reason="oauth_takeover_prevention"
                    )
                    self._repo.update_last_login(conn, existing.id, now)
                    enqueue_outbox_event(
                        conn,
                        topic="email.send",
                        payload={
                            "template": "oauth_linked",
                            "to": existing.email,
                            "data": {},
                        },
                        clock=self._clock,
                    )
                    self._repo.record_audit_event(
                        conn,
                        event_id=self._ids.new_id(),
                        user_id=existing.id,
                        action="oauth_linked",
                        at=now,
                        ip_prefix=ip_prefix,
                        meta={
                            "provider": "google",
                            "cleared_unverified_password": True,
                        },
                    )
                    resolved_user_id = existing.id
                    resolved_token_version = new_ver

            if not inactive_account and resolved_user_id is not None:
                self._repo.create_session(
                    conn,
                    sid=sid,
                    user_id=resolved_user_id,
                    family_id=family_id,
                    refresh_hash=refresh_hash,
                    now=now,
                    idle_expires_at=now + REFRESH_IDLE_TTL,
                    absolute_expires_at=now + REFRESH_ABSOLUTE_TTL,
                    user_agent=_summarize_user_agent(user_agent),
                    ip_prefix=ip_prefix,
                )

        if inactive_account or resolved_user_id is None:
            return OAuthCallbackResult(redirect_to="/entrar?erro=google", tokens=None)

        self._user_cache.set(
            resolved_user_id,
            UserAuthState(
                token_version=resolved_token_version,
                email_verified=True,
                status="active",
            ),
        )
        access_token = self._jwt.issue(
            user_id=resolved_user_id,
            sid=sid,
            token_version=resolved_token_version,
            email_verified=True,
        )
        return OAuthCallbackResult(
            redirect_to=return_to,
            tokens=AuthTokensResult(
                user=User(
                    id=resolved_user_id,
                    email_verified=True,
                    token_version=resolved_token_version,
                    status="active",
                    sid=sid,
                ),
                access_token=access_token,
                refresh_token=raw_refresh,
                csrf_token=self.csrf_for_sid(sid),
            ),
        )

    def unlink_google(self, *, user: User, client_ip: str | None = None) -> None:
        self._require_active_session_in_db(user)
        now = self._clock.now()
        ip_prefix = ip_prefix_from_str(client_ip)
        with self._db.transaction() as conn:
            user_row = self._repo.get_user_by_id(conn, user.id)
            if user_row is None or user_row.status != "active":
                raise AppError(401, "SESSION_REVOKED", "Sessão inválida.")
            if user_row.password_hash is None:
                raise AppError(
                    409,
                    "OAUTH_UNLINK_FORBIDDEN",
                    "Defina uma senha antes de desvincular sua conta Google.",
                )
            deleted = self._repo.delete_oauth_account(conn, user.id, "google")
            if not deleted:
                raise AppError(404, "NOT_FOUND", "Vínculo com Google não encontrado.")
            self._repo.record_audit_event(
                conn,
                event_id=self._ids.new_id(),
                user_id=user.id,
                action="oauth_unlinked",
                at=now,
                ip_prefix=ip_prefix,
                meta={"provider": "google"},
            )

    def get_me(self, user: User) -> MeView:
        if self._auth.mode == "local":
            now = self._clock.now()
            return MeView(
                id=LOCAL_DEV_USER_ID,
                email="dev@localhost",
                display_name="Desenvolvedor Local",
                email_verified=True,
                has_password=False,
                providers=(),
                status="active",
                terms_version=self._auth.terms_version,
                accepted_at=now,
                created_at=now,
                last_login_at=now,
            )
        with self._db.connect() as conn:
            row = self._repo.get_user_by_id(conn, user.id)
            if row is None or row.status != "active":
                raise AppError(401, "SESSION_REVOKED", "Sessão inválida.")
            providers = self._repo.list_user_providers(conn, user.id)
        return _to_me_view(row, providers)

    def update_me(self, *, user: User, display_name: str) -> MeView:
        clean_name = display_name.strip()[:120]
        if self._auth.mode == "local":
            me = self.get_me(user)
            return me.model_copy(update={"display_name": clean_name})
        now = self._clock.now()
        with self._db.transaction() as conn:
            row = self._repo.update_display_name(conn, user.id, clean_name, now)
            if row is None or row.status != "active":
                raise AppError(401, "SESSION_REVOKED", "Sessão inválida.")
            providers = self._repo.list_user_providers(conn, user.id)
        return _to_me_view(row, providers)

    def delete_me(
        self,
        *,
        user: User,
        password: str | None = None,
        client_ip: str | None = None,
    ) -> None:
        self._require_active_session_in_db(user)
        now = self._clock.now()
        ip_prefix = ip_prefix_from_str(client_ip)
        with self._db.connect() as conn:
            user_row = self._repo.get_user_by_id(conn, user.id)
        if user_row is None or user_row.status != "active":
            raise AppError(401, "SESSION_REVOKED", "Sessão inválida.")
        if user_row.password_hash is not None:
            verified, _ = verify_password(user_row.password_hash, password or "")
            if not verified:
                raise AppError(401, "INVALID_CREDENTIALS", "Senha inválida.")

        with self._db.transaction() as conn:
            self._repo.mark_user_pending_deletion(
                conn,
                user.id,
                now=now,
                scheduled_for=now + DELETION_GRACE_TTL,
            )
            self._repo.revoke_all_user_sessions(
                conn, user.id, now=now, reason="account_deletion"
            )
            enqueue_outbox_event(
                conn,
                topic="email.send",
                payload={
                    "template": "deletion_scheduled",
                    "to": user_row.email,
                    "data": {},
                },
                clock=self._clock,
            )
            self._repo.record_audit_event(
                conn,
                event_id=self._ids.new_id(),
                user_id=user.id,
                action="account_deletion_requested",
                at=now,
                ip_prefix=ip_prefix,
            )
        self._user_cache.invalidate(user.id)

    def export_me(self, *, user: User, client_ip: str | None = None) -> bytes:
        self._require_active_session_in_db(user)
        rl = self._rate_limiter.consume(
            f"export:user:{user.id}", limit=1, window_seconds=86400
        )
        if not rl.allowed:
            raise AppError(
                429,
                "RATE_LIMITED",
                "Você já gerou uma exportação hoje. Tente novamente amanhã.",
                headers={"Retry-After": str(rl.retry_after_seconds)},
            )

        now = self._clock.now()
        ip_prefix = ip_prefix_from_str(client_ip)
        with self._db.transaction() as conn:
            user_row = self._repo.get_user_by_id(conn, user.id)
            if user_row is None or user_row.status != "active":
                raise AppError(401, "SESSION_REVOKED", "Sessão inválida.")
            providers = self._repo.list_user_providers(conn, user.id)
            audits = self._repo.list_audit_events_for_user(conn, user.id)
            self._repo.record_audit_event(
                conn,
                event_id=self._ids.new_id(),
                user_id=user.id,
                action="account_data_exported",
                at=now,
                ip_prefix=ip_prefix,
            )

        profile_doc = {
            "id": str(user_row.id),
            "email": user_row.email,
            "display_name": user_row.display_name,
            "email_verified_at": (
                user_row.email_verified_at.isoformat()
                if user_row.email_verified_at
                else None
            ),
            "status": user_row.status,
            "has_password": user_row.password_hash is not None,
            "oauth_providers": list(providers),
            "terms_version": user_row.terms_version,
            "accepted_at": (
                user_row.accepted_at.isoformat() if user_row.accepted_at else None
            ),
            "created_at": user_row.created_at.isoformat(),
            "last_login_at": (
                user_row.last_login_at.isoformat() if user_row.last_login_at else None
            ),
        }
        audit_doc = [
            {
                "id": str(item["id"]),
                "action": item["action"],
                "at": item["at"].isoformat()
                if hasattr(item["at"], "isoformat")
                else str(item["at"]),
                "ip_prefix": item["ip_prefix"],
                "meta": item["meta"],
            }
            for item in audits
        ]
        collected = (
            self._library_export_collector(user.id)
            if self._library_export_collector is not None
            else None
        )
        projects_doc = collected["projects"] if collected is not None else []
        assets_doc = collected["assets"] if collected is not None else []
        asset_files: dict[str, bytes] = (
            dict(collected["asset_files"]) if collected is not None else {}
        )
        usage_doc = collected["usage"] if collected is not None else None

        files_list = ["profile.json", "audit_events.json", "projects.json"]
        if collected is not None:
            files_list.extend(["assets.json", "usage.json"])
            files_list.extend(sorted(asset_files.keys()))

        manifest_doc = {
            "schema_version": 1,
            "exported_at": now.isoformat(),
            "files": files_list,
        }

        buf = BytesIO()
        with ZipFile(buf, "w", compression=ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps(manifest_doc, indent=2))
            zf.writestr(
                "profile.json", json.dumps(profile_doc, indent=2, ensure_ascii=False)
            )
            zf.writestr(
                "audit_events.json", json.dumps(audit_doc, indent=2, ensure_ascii=False)
            )
            zf.writestr(
                "projects.json", json.dumps(projects_doc, indent=2, ensure_ascii=False)
            )
            if collected is not None:
                zf.writestr(
                    "assets.json",
                    json.dumps(assets_doc, indent=2, ensure_ascii=False),
                )
                zf.writestr(
                    "usage.json",
                    json.dumps(usage_doc, indent=2, ensure_ascii=False),
                )
                for path, content in sorted(asset_files.items()):
                    zf.writestr(path, content)
        return buf.getvalue()

    def disable_user_by_email(self, email: str) -> bool:
        """Disable a user account and revoke all sessions (SPEC-19 LCH-04)."""
        normalized = email.strip().lower()
        now = self._clock.now()
        with self._db.transaction() as conn:
            user_row = self._repo.get_user_by_email(conn, normalized)
            if user_row is None:
                return False
            self._repo.set_user_disabled(conn, user_row.id, now)
            self._repo.revoke_all_user_sessions(
                conn, user_row.id, now=now, reason="admin_disabled"
            )
            self._repo.record_audit_event(
                conn,
                event_id=self._ids.new_id(),
                user_id=user_row.id,
                action="user_disabled_by_admin",
                at=now,
                ip_prefix=None,
            )
        self._user_cache.invalidate(user_row.id)
        return True


def _to_me_view(row: UserRow, providers: tuple[str, ...]) -> MeView:
    return MeView(
        id=row.id,
        email=row.email,
        display_name=row.display_name,
        email_verified=row.email_verified_at is not None,
        has_password=row.password_hash is not None,
        providers=providers,
        status=row.status,
        terms_version=row.terms_version,
        accepted_at=row.accepted_at,
        created_at=row.created_at,
        last_login_at=row.last_login_at,
    )


def extract_access_token(request: Request) -> str | None:
    """Read access JWT from __Host-vz_at cookie or Authorization: Bearer fallback."""
    cookie_token = request.cookies.get("__Host-vz_at")
    if cookie_token:
        return cookie_token
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        candidate = auth_header[7:].strip()
        return candidate or None
    return None


def _get_identity_service(request: Request) -> IdentityService:
    svc = getattr(request.app.state, "identity_service", None)
    if not isinstance(svc, IdentityService):
        raise AppError(500, "INTERNAL_ERROR", "Serviço de identidade indisponível.")
    return svc


def require_user(request: Request) -> User:
    """FastAPI dependency enforcing authenticated user and CSRF token on mutations (AUTH-14)."""
    svc = _get_identity_service(request)
    if svc.auth_mode == "local":
        user = svc.local_user()
        request.state.pseudonym_user_id = svc.pseudonym(user.id)
        if request.method not in {"GET", "HEAD", "OPTIONS"} and user.sid is not None:
            svc.verify_csrf(user.sid, request.headers.get("x-csrf-token", ""))
        return user

    token = extract_access_token(request)
    if not token:
        raise AppError(401, "AUTH_REQUIRED", "Autenticação necessária.")
    user = svc.authenticate_access_token(token)
    request.state.pseudonym_user_id = svc.pseudonym(user.id)
    if request.method not in {"GET", "HEAD", "OPTIONS"} and user.sid is not None:
        svc.verify_csrf(user.sid, request.headers.get("x-csrf-token", ""))
    return user


def require_verified_user(
    request: Request,
    user: Annotated[User, Depends(require_user)],
) -> User:
    """FastAPI dependency requiring a verified email address (AUTH-07, AUTH-14)."""
    svc = _get_identity_service(request)
    return svc.ensure_fresh_verified_user(user)
