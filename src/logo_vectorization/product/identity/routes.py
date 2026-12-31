"""FastAPI routers for /v2/auth/* and /v2/me* (SPEC-13)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Request, Response
from fastapi.responses import RedirectResponse

from ..platform.errors import AppError, ErrorEnvelopeModel, app_error_response
from ..platform.http import extract_client_ip
from .models import (
    ChangePasswordRequest,
    DeleteAccountRequest,
    DeviceSessionListView,
    ForgotPasswordRequest,
    LoginRequest,
    MeView,
    OkMessageView,
    RegisterRequest,
    ResetPasswordRequest,
    SessionUserView,
    SessionView,
    UpdateMeRequest,
    User,
    VerifyEmailRequest,
)
from .service import (
    IdentityService,
    extract_access_token,
    require_user,
)
from .tokens import ACCESS_TOKEN_TTL_SECONDS

ACCESS_COOKIE_NAME = "__Host-vz_at"
REFRESH_COOKIE_NAME = "__Secure-vz_rt"
OAUTH_COOKIE_NAME = "__Secure-vz_oauth"

_REFRESH_MAX_AGE = 30 * 24 * 3600


def _set_access_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=token,
        max_age=ACCESS_TOKEN_TTL_SECONDS,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )


def _set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=token,
        max_age=_REFRESH_MAX_AGE,
        path="/v2/auth",
        secure=True,
        httponly=True,
        samesite="strict",
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(
        key=ACCESS_COOKIE_NAME,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path="/v2/auth",
        secure=True,
        httponly=True,
        samesite="strict",
    )


def _set_oauth_cookie(response: Response, value: str) -> None:
    response.set_cookie(
        key=OAUTH_COOKIE_NAME,
        value=value,
        max_age=600,
        path="/v2/auth/oauth",
        secure=True,
        httponly=True,
        samesite="lax",
    )


def _clear_oauth_cookie(response: Response) -> None:
    response.delete_cookie(
        key=OAUTH_COOKIE_NAME,
        path="/v2/auth/oauth",
        secure=True,
        httponly=True,
        samesite="lax",
    )


def build_identity_router(service: IdentityService, *, frontend_url: str) -> APIRouter:
    """Build the /v2/auth/* and /v2/me* router bound to `service`.

    `frontend_url` is where Google sign-in returns, as the API can have its own origin.
    """
    router = APIRouter(
        prefix="/v2",
        responses={
            401: {"model": ErrorEnvelopeModel},
            403: {"model": ErrorEnvelopeModel},
            404: {"model": ErrorEnvelopeModel},
            422: {"model": ErrorEnvelopeModel},
            429: {"model": ErrorEnvelopeModel},
        },
    )

    @router.get("/auth/session", response_model=SessionView, tags=["auth"])
    def get_session(request: Request) -> SessionView:
        token = extract_access_token(request)
        view = service.get_session_view(token)
        if view.user is not None:
            request.state.pseudonym_user_id = service.pseudonym(view.user.id)
        return view

    @router.post(
        "/auth/register",
        response_model=SessionView,
        status_code=201,
        tags=["auth"],
    )
    def register(
        payload: RegisterRequest, request: Request, response: Response
    ) -> SessionView:
        tokens = service.register(
            email=payload.email,
            password=payload.password,
            display_name=payload.display_name,
            invite_code=payload.invite_code,
            terms_accepted=payload.terms_accepted,
            terms_version=payload.terms_version,
            client_ip=extract_client_ip(request),
            user_agent=request.headers.get("user-agent", ""),
        )
        request.state.pseudonym_user_id = service.pseudonym(tokens.user.id)
        _set_access_cookie(response, tokens.access_token)
        _set_refresh_cookie(response, tokens.refresh_token)
        return SessionView(
            authenticated=True,
            user=SessionUserView(
                id=tokens.user.id,
                email=payload.email.strip().lower(),
                display_name=payload.display_name.strip()[:120],
                email_verified=False,
                has_password=True,
                providers=(),
            ),
            csrf_token=tokens.csrf_token,
        )

    @router.post("/auth/login", status_code=204, tags=["auth"])
    def login(payload: LoginRequest, request: Request) -> Response:
        tokens = service.login(
            email=payload.email,
            password=payload.password,
            client_ip=extract_client_ip(request),
            user_agent=request.headers.get("user-agent", ""),
        )
        request.state.pseudonym_user_id = service.pseudonym(tokens.user.id)
        response = Response(status_code=204)
        _set_access_cookie(response, tokens.access_token)
        _set_refresh_cookie(response, tokens.refresh_token)
        return response

    @router.post("/auth/refresh", status_code=204, tags=["auth"])
    def refresh(request: Request) -> Response:
        refresh_token = request.cookies.get(REFRESH_COOKIE_NAME)
        try:
            refreshed = service.refresh(
                refresh_token=refresh_token,
                client_ip=extract_client_ip(request),
            )
        except AppError as exc:
            err_resp = app_error_response(
                exc, request_id=getattr(request.state, "request_id", None)
            )
            if exc.status == 401:
                _clear_auth_cookies(err_resp)
            return err_resp

        response = Response(status_code=204)
        _set_access_cookie(response, refreshed.access_token)
        if refreshed.refresh_token is not None:
            _set_refresh_cookie(response, refreshed.refresh_token)
        return response

    @router.post("/auth/logout", status_code=204, tags=["auth"])
    def logout(request: Request) -> Response:
        token = extract_access_token(request)
        sid: UUID | None = None
        if token:
            try:
                user = service.authenticate_access_token(token)
                sid = user.sid
                request.state.pseudonym_user_id = service.pseudonym(user.id)
                if sid is not None:
                    service.verify_csrf(sid, request.headers.get("x-csrf-token", ""))
            except AppError as exc:
                if exc.code == "CSRF_REJECTED":
                    raise
        service.logout(
            refresh_token=request.cookies.get(REFRESH_COOKIE_NAME),
            sid=sid,
        )
        response = Response(status_code=204)
        _clear_auth_cookies(response)
        return response

    @router.post("/auth/logout-all", status_code=204, tags=["auth"])
    def logout_all(
        request: Request,
        user: Annotated[User, Depends(require_user)],
    ) -> Response:
        service.logout_all(
            user_id=user.id,
            client_ip=extract_client_ip(request),
        )
        response = Response(status_code=204)
        _clear_auth_cookies(response)
        return response

    @router.get(
        "/auth/sessions",
        response_model=DeviceSessionListView,
        tags=["auth"],
    )
    def list_sessions(
        user: Annotated[User, Depends(require_user)],
    ) -> DeviceSessionListView:
        return service.list_sessions(user_id=user.id, current_sid=user.sid)

    @router.delete("/auth/sessions/{session_id}", status_code=204, tags=["auth"])
    def revoke_session(
        session_id: UUID,
        user: Annotated[User, Depends(require_user)],
    ) -> Response:
        service.revoke_session(user_id=user.id, session_id=session_id)
        return Response(status_code=204)

    @router.post("/auth/verify-email", response_model=OkMessageView, tags=["auth"])
    def verify_email(payload: VerifyEmailRequest, request: Request) -> OkMessageView:
        service.verify_email(
            token=payload.token,
            client_ip=extract_client_ip(request),
        )
        return OkMessageView(message="Email verificado com sucesso.")

    @router.post(
        "/auth/verify-email/resend",
        response_model=OkMessageView,
        status_code=202,
        tags=["auth"],
    )
    def resend_verification(
        user: Annotated[User, Depends(require_user)],
    ) -> OkMessageView:
        service.resend_verification(user_id=user.id)
        return OkMessageView(
            message="Se o endereço ainda não foi verificado, enviaremos um novo link."
        )

    @router.post(
        "/auth/password/forgot",
        response_model=OkMessageView,
        status_code=202,
        tags=["auth"],
    )
    def forgot_password(
        payload: ForgotPasswordRequest, request: Request
    ) -> OkMessageView:
        service.forgot_password(
            email=payload.email,
            client_ip=extract_client_ip(request),
        )
        return OkMessageView(
            message="Se houver uma conta com este email, enviaremos um link para redefinir a senha."
        )

    @router.post("/auth/password/reset", status_code=204, tags=["auth"])
    def reset_password(payload: ResetPasswordRequest, request: Request) -> Response:
        tokens = service.reset_password(
            token=payload.token,
            new_password=payload.password,
            client_ip=extract_client_ip(request),
            user_agent=request.headers.get("user-agent", ""),
        )
        request.state.pseudonym_user_id = service.pseudonym(tokens.user.id)
        response = Response(status_code=204)
        _set_access_cookie(response, tokens.access_token)
        _set_refresh_cookie(response, tokens.refresh_token)
        return response

    @router.get("/auth/oauth/google/start", status_code=302, tags=["auth"])
    def google_oauth_start(
        request: Request,
        return_to: str | None = None,
    ) -> Response:
        callback_url = str(request.url_for("google_oauth_callback"))
        started = service.start_google_oauth(
            callback_url=callback_url,
            return_to=return_to,
        )
        response = RedirectResponse(url=started.authorization_url, status_code=302)
        _set_oauth_cookie(response, started.sealed_cookie)
        return response

    @router.get(
        "/auth/oauth/google/callback",
        name="google_oauth_callback",
        status_code=302,
        tags=["auth"],
    )
    def google_oauth_callback(
        request: Request,
        code: str | None = None,
        state: str | None = None,
    ) -> Response:
        callback_url = str(request.url_for("google_oauth_callback"))
        result = service.finish_google_oauth(
            callback_url=callback_url,
            code=code,
            state=state,
            sealed_cookie=request.cookies.get(OAUTH_COOKIE_NAME),
            client_ip=extract_client_ip(request),
            user_agent=request.headers.get("user-agent", ""),
        )
        response = RedirectResponse(
            url=f"{frontend_url}{result.redirect_to}", status_code=302
        )
        _clear_oauth_cookie(response)
        if result.tokens is not None:
            request.state.pseudonym_user_id = service.pseudonym(result.tokens.user.id)
            _set_access_cookie(response, result.tokens.access_token)
            _set_refresh_cookie(response, result.tokens.refresh_token)
        return response

    @router.get("/me", response_model=MeView, tags=["me"])
    def get_me(user: Annotated[User, Depends(require_user)]) -> MeView:
        return service.get_me(user)

    @router.patch("/me", response_model=MeView, tags=["me"])
    def update_me(
        payload: UpdateMeRequest,
        user: Annotated[User, Depends(require_user)],
    ) -> MeView:
        return service.update_me(user=user, display_name=payload.display_name)

    @router.put("/me/password", status_code=204, tags=["me"])
    def change_password(
        payload: ChangePasswordRequest,
        request: Request,
        user: Annotated[User, Depends(require_user)],
    ) -> Response:
        new_access_token = service.change_password(
            user=user,
            current_password=payload.current_password,
            new_password=payload.new_password,
            client_ip=extract_client_ip(request),
        )
        response = Response(status_code=204)
        _set_access_cookie(response, new_access_token)
        return response

    @router.delete("/me", status_code=204, tags=["me"])
    def delete_me(
        request: Request,
        user: Annotated[User, Depends(require_user)],
        payload: Annotated[DeleteAccountRequest | None, Body()] = None,
    ) -> Response:
        service.delete_me(
            user=user,
            password=payload.password if payload is not None else None,
            client_ip=extract_client_ip(request),
        )
        response = Response(status_code=204)
        _clear_auth_cookies(response)
        return response

    @router.delete("/me/oauth/google", status_code=204, tags=["me"])
    def unlink_google(
        request: Request,
        user: Annotated[User, Depends(require_user)],
    ) -> Response:
        service.unlink_google(
            user=user,
            client_ip=extract_client_ip(request),
        )
        return Response(status_code=204)

    @router.get("/me/export", tags=["me"])
    def export_me(
        request: Request,
        user: Annotated[User, Depends(require_user)],
    ) -> Response:
        zip_bytes = service.export_me(
            user=user,
            client_ip=extract_client_ip(request),
        )
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="vetoriza-export.zip"'
            },
        )

    return router
