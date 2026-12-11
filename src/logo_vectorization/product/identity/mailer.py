"""Transactional mailer port, pt-BR templates, ConsoleMailer, and ResendMailer."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

import httpx


@dataclass(frozen=True)
class EmailMessage:
    """Rendered transactional email message."""

    template: str
    to: str
    subject: str
    text_body: str
    html_body: str
    data: dict[str, Any]


class Mailer(Protocol):
    """Port for sending transactional emails (SPEC-13 AUTH-16)."""

    def send(self, template: str, to: str, data: Mapping[str, Any]) -> None:
        """Deliver one rendered template email to `to`."""
        ...


def render_email(template: str, to: str, data: Mapping[str, Any]) -> EmailMessage:
    """Render pt-BR transactional email templates (AUTH-16)."""
    payload = dict(data)
    link = str(payload.get("link", ""))

    if template == "verify_email":
        subject = "Confirme seu email na Vetoriza"
        text_body = (
            "Olá,\n\n"
            "Confirme seu endereço de email para liberar todos os recursos de exportação:\n"
            f"{link}\n\n"
            "Este link expira em 24 horas.\n"
        )
        html_body = (
            "<p>Olá,</p>"
            "<p>Confirme seu endereço de email para liberar todos os recursos de exportação:</p>"
            f'<p><a href="{link}">Confirmar email</a></p>'
            "<p>Este link expira em 24 horas.</p>"
        )
    elif template == "reset_password":
        subject = "Redefinição de senha na Vetoriza"
        text_body = (
            "Olá,\n\n"
            "Recebemos um pedido para redefinir a senha da sua conta.\n"
            f"Acesse o link abaixo (válido por 1 hora):\n{link}\n\n"
            "Se você não solicitou essa alteração, ignore este email.\n"
        )
        html_body = (
            "<p>Olá,</p>"
            "<p>Recebemos um pedido para redefinir a senha da sua conta.</p>"
            f'<p><a href="{link}">Redefinir senha</a> (válido por 1 hora)</p>'
            "<p>Se você não solicitou essa alteração, ignore este email.</p>"
        )
    elif template == "duplicate_signup":
        subject = "Tentativa de cadastro na Vetoriza"
        text_body = (
            "Olá,\n\n"
            "Alguém tentou criar uma conta na Vetoriza usando este endereço de email, "
            "mas você já possui cadastro.\n"
            "Se foi você, acesse a página de entrada ou recupere sua senha.\n"
        )
        html_body = (
            "<p>Olá,</p>"
            "<p>Alguém tentou criar uma conta na Vetoriza usando este endereço de email, "
            "mas você já possui cadastro.</p>"
            "<p>Se foi você, acesse a página de entrada ou recupere sua senha.</p>"
        )
    elif template == "oauth_linked":
        subject = "Conta Google vinculada à sua conta Vetoriza"
        text_body = (
            "Olá,\n\n"
            "Sua conta Google foi vinculada à sua conta na Vetoriza.\n"
            "Caso a conta ainda não estivesse verificada, a senha anterior foi removida por segurança.\n"
        )
        html_body = (
            "<p>Olá,</p>"
            "<p>Sua conta Google foi vinculada à sua conta na Vetoriza.</p>"
            "<p>Caso a conta ainda não estivesse verificada, a senha anterior foi removida por segurança.</p>"
        )
    elif template == "password_changed":
        subject = "Sua senha na Vetoriza foi alterada"
        text_body = (
            "Olá,\n\n"
            "A senha da sua conta na Vetoriza foi alterada com sucesso.\n"
            "Se você não reconhece esta ação, redefina sua senha imediatamente.\n"
        )
        html_body = (
            "<p>Olá,</p>"
            "<p>A senha da sua conta na Vetoriza foi alterada com sucesso.</p>"
            "<p>Se você não reconhece esta ação, redefina sua senha imediatamente.</p>"
        )
    elif template == "deletion_scheduled":
        subject = "Exclusão da sua conta Vetoriza agendada"
        text_body = (
            "Olá,\n\n"
            "Recebemos o pedido de exclusão da sua conta. Suas sessões foram encerradas "
            "e seus dados serão removidos permanentemente em até 30 dias.\n"
        )
        html_body = (
            "<p>Olá,</p>"
            "<p>Recebemos o pedido de exclusão da sua conta. Suas sessões foram encerradas "
            "e seus dados serão removidos permanentemente em até 30 dias.</p>"
        )
    else:
        raise ValueError(f"Unknown email template: {template!r}")

    return EmailMessage(
        template=template,
        to=to,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
        data=payload,
    )


class ConsoleMailer:
    """Dev/test mailer storing rendered messages in memory and optional temp/log directory."""

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory
        self.messages: list[EmailMessage] = []
        if self.directory is not None:
            self.directory.mkdir(parents=True, exist_ok=True)

    def send(self, template: str, to: str, data: Mapping[str, Any]) -> None:
        msg = render_email(template, to, data)
        self.messages.append(msg)
        if self.directory is not None:
            self.directory.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            out_path = self.directory / f"{stamp}_{template}_{uuid4().hex[:8]}.json"
            out_path.write_text(
                json.dumps(
                    {
                        "template": msg.template,
                        "to": msg.to,
                        "subject": msg.subject,
                        "text_body": msg.text_body,
                        "html_body": msg.html_body,
                        "data": msg.data,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )


class ResendMailer:
    """Resend transactional email adapter using httpx."""

    def __init__(
        self,
        *,
        api_key: str,
        from_address: str,
        endpoint: str = "https://api.resend.com/emails",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._from_address = from_address
        self._endpoint = endpoint
        self._transport = transport

    async def send_async(self, template: str, to: str, data: Mapping[str, Any]) -> None:
        msg = render_email(template, to, data)
        async with httpx.AsyncClient(timeout=10.0, transport=self._transport) as client:
            response = await client.post(
                self._endpoint,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": self._from_address,
                    "to": [msg.to],
                    "subject": msg.subject,
                    "text": msg.text_body,
                    "html": msg.html_body,
                },
            )
            response.raise_for_status()

    def send(self, template: str, to: str, data: Mapping[str, Any]) -> None:
        asyncio.run(self.send_async(template, to, data))


def build_mailer(
    *,
    provider: str,
    from_address: str,
    console_dir: Path | None = None,
    resend_api_key: str | None = None,
) -> Mailer:
    """Construct the configured Mailer adapter."""
    if provider == "resend":
        if not resend_api_key:
            raise ValueError("RESEND_API_KEY is required when MAIL_PROVIDER=resend.")
        return ResendMailer(api_key=resend_api_key, from_address=from_address)
    return ConsoleMailer(directory=console_dir)
