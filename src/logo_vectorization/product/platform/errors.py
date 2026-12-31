"""Structured application errors, HTTP mapping, and OpenAPI error table."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict


class ErrorDetailModel(BaseModel):
    """Public error payload inside ErrorEnvelope."""

    model_config = ConfigDict(frozen=True)

    code: str
    message: str
    issue: dict[str, Any] | None = None
    request_id: str | None = None


class ErrorEnvelopeModel(BaseModel):
    """Top-level error response envelope."""

    model_config = ConfigDict(frozen=True)

    error: ErrorDetailModel


@dataclass(frozen=True)
class ErrorSpec:
    """Catalog entry documenting one API error code for OpenAPI."""

    code: str
    http_status: int
    description: str


ERROR_TABLE: tuple[ErrorSpec, ...] = (
    ErrorSpec("AUTH_REQUIRED", 401, "Autenticação necessária para acessar o recurso."),
    ErrorSpec(
        "TOKEN_EXPIRED", 401, "Token de acesso expirado; tente renovar a sessão."
    ),
    ErrorSpec("SESSION_REVOKED", 401, "Sessão revogada ou comprometida."),
    ErrorSpec("INVALID_CREDENTIALS", 401, "Credenciais inválidas."),
    ErrorSpec("EMAIL_TAKEN", 409, "Já existe uma conta cadastrada com este email."),
    ErrorSpec("EMAIL_NOT_VERIFIED", 403, "Verifique seu email para usar este recurso."),
    ErrorSpec("QUOTA_EXCEEDED", 402, "Cota do plano excedida."),
    ErrorSpec("RATE_LIMITED", 429, "Limite de requisições excedido; tente mais tarde."),
    ErrorSpec("CSRF_REJECTED", 403, "Cabeçalho X-CSRF-Token ausente ou inválido."),
    ErrorSpec("ORIGIN_REJECTED", 403, "Cabeçalho Origin ausente ou não permitido."),
    ErrorSpec("INVALID_REQUEST", 422, "Requisição fora do contrato da API."),
    ErrorSpec("INVALID_TOKEN", 422, "Token inválido, expirado ou já utilizado."),
    ErrorSpec(
        "WEAK_PASSWORD", 422, "A senha não atende aos requisitos mínimos de segurança."
    ),
    ErrorSpec("DISPOSABLE_EMAIL", 422, "Emails descartáveis não são permitidos."),
    ErrorSpec(
        "INVITE_REQUIRED", 403, "Cadastro restrito a convidados com código válido."
    ),
    ErrorSpec("SIGNUP_CLOSED", 403, "Novos cadastros estão temporariamente fechados."),
    ErrorSpec(
        "OAUTH_UNLINK_FORBIDDEN", 409, "Defina uma senha antes de desvincular o Google."
    ),
    ErrorSpec("OAUTH_UNAVAILABLE", 503, "Login com Google não está configurado."),
    ErrorSpec(
        "OAUTH_ERROR", 502, "Não foi possível concluir a autenticação com o Google."
    ),
    ErrorSpec("NOT_FOUND", 404, "Recurso não encontrado."),
    ErrorSpec("MEDIA_TYPE", 415, "Tipo de conteúdo não suportado."),
    ErrorSpec("LIMIT_EXCEEDED", 413, "Arquivo ou operação excede o limite permitido."),
    ErrorSpec("TIMEOUT", 408, "Tempo limite da operação excedido."),
    ErrorSpec("INVALID_INPUT", 422, "Arquivo inválido, corrompido ou incompatível."),
    ErrorSpec(
        "UNSUPPORTED_FEATURE", 422, "Recurso ou formato de arquivo não suportado."
    ),
    ErrorSpec(
        "REVISION_CONFLICT",
        409,
        "Conflito de revisão da seleção; recarregue e tente novamente.",
    ),
    ErrorSpec(
        "INVALID_SELECTION", 422, "A seleção não corresponde às detecções do documento."
    ),
    ErrorSpec(
        "UPLOAD_INCOMPLETE",
        422,
        "Envio direto ao armazenamento incompleto ou expirado.",
    ),
    ErrorSpec(
        "UPLOAD_HASH_MISMATCH",
        422,
        "O hash do arquivo enviado não confere com o esperado.",
    ),
    ErrorSpec(
        "DOCUMENT_ARCHIVED",
        409,
        "O arquivo original expirou e foi arquivado; envie novamente para reprocessar.",
    ),
    ErrorSpec(
        "STORAGE_QUOTA_EXCEEDED", 402, "Cota de armazenamento de logos excedida."
    ),
    ErrorSpec(
        "QUEUE_FULL",
        429,
        "Limite de jobs enfileirados por usuário atingido; aguarde a conclusão.",
    ),
    ErrorSpec(
        "INVALID_IDEMPOTENCY_KEY",
        422,
        "Cabeçalho Idempotency-Key ausente ou inválido.",
    ),
    ErrorSpec(
        "IDEMPOTENCY_CONFLICT",
        409,
        "Esta chave de idempotência pertence a outra requisição.",
    ),
    ErrorSpec(
        "WORKER_LOST",
        503,
        "O processamento foi interrompido antes da conclusão.",
    ),
    ErrorSpec(
        "PRINT_FAILED",
        503,
        "Não foi possível renderizar o arquivo de impressão.",
    ),
    ErrorSpec(
        "OUTLINE_FAILED",
        503,
        "Não foi possível renderizar o contorno do logo.",
    ),
    ErrorSpec(
        "EXPORT_EXPIRED",
        410,
        "O arquivo exportado expirou e foi removido; exporte novamente.",
    ),
    ErrorSpec("INTERNAL_ERROR", 500, "Erro interno inesperado."),
)

ERROR_CODES_BY_NAME: dict[str, ErrorSpec] = {spec.code: spec for spec in ERROR_TABLE}


class AppError(Exception):
    """Domain or HTTP boundary error serialized into the standard JSON envelope."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        issue: BaseModel | Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.issue = issue
        self.headers = dict(headers) if headers else {}
        self.details = dict(details) if details else {}


def app_error_response(
    error: AppError, *, request_id: str | None = None
) -> JSONResponse:
    """Serialize an AppError into the standard JSON error response."""
    issue_payload: Any
    if isinstance(error.issue, BaseModel):
        issue_payload = error.issue.model_dump(mode="json")
    else:
        issue_payload = dict(error.issue) if error.issue is not None else None

    error_body: dict[str, Any] = {
        "code": error.code,
        "message": error.message,
        "issue": issue_payload,
    }
    if error.details:
        error_body.update(error.details)
    if error.status >= 500 and request_id:
        error_body["request_id"] = request_id

    headers = dict(error.headers)
    if error.status == 401 and "WWW-Authenticate" not in headers:
        headers["WWW-Authenticate"] = "Bearer"
    if request_id and "X-Request-ID" not in headers:
        headers["X-Request-ID"] = request_id

    return JSONResponse(
        {"error": error_body},
        status_code=error.status,
        headers=headers or None,
    )


def inject_error_documentation(openapi_spec: dict[str, Any]) -> dict[str, Any]:
    """Attach the centralized error code catalog to an OpenAPI schema."""
    schemas = openapi_spec.setdefault("components", {}).setdefault("schemas", {})
    schemas["ErrorCode"] = {
        "type": "string",
        "enum": [spec.code for spec in ERROR_TABLE],
        "description": "Catalog of application error codes.",
    }
    openapi_spec["x-error-codes"] = [
        {
            "code": spec.code,
            "http_status": spec.http_status,
            "description": spec.description,
        }
        for spec in ERROR_TABLE
    ]
    return openapi_spec
