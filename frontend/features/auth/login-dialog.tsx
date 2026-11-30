"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import IconButton from "@mui/material/IconButton";
import TextField from "@mui/material/TextField";
import { ArrowRightIcon, LockKeyIcon, XIcon } from "@phosphor-icons/react/ssr";
import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { body, json, request, requestErrorMessage } from "../../lib/api";

export type EditorSession = { mode: "local" | "hosted"; authenticated: boolean };

export function LoginDialog({ close }: { close: () => void }) {
  const [needsKey, setNeedsKey] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    json<EditorSession>("/v1/auth/session", undefined, { signal: controller.signal })
      .then((session) => {
        if (controller.signal.aborted) return;
        if (session.authenticated || session.mode === "local") window.location.assign("/mesa");
        else setNeedsKey(true);
      })
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) setError(requestErrorMessage(cause));
      });
    return () => controller.abort();
  }, [attempt]);

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const accessKey = new FormData(event.currentTarget).get("access_key");
    try {
      await request("/v1/auth/login", undefined, body({ access_key: accessKey }, "POST"));
      window.location.assign("/mesa");
    } catch (cause) {
      setError(requestErrorMessage(cause));
      setBusy(false);
    }
  }

  return <Dialog open onClose={() => { if (!busy) close(); }} fullWidth maxWidth="xs"
    aria-labelledby="login-heading" aria-describedby="login-description" slotProps={{ paper: { className: "landing-login" } }}>
    <div className="landing-login-heading">
      <span className="landing-mark" aria-hidden="true"><LockKeyIcon size={22} weight="bold" /></span>
      <IconButton type="button" aria-label="Fechar" disabled={busy} onClick={close}><XIcon size={20} aria-hidden="true" /></IconButton>
    </div>
    <h2 id="login-heading" className="heading-5">Acessar a mesa</h2>
    <p id="login-description" className="body-3">
      {needsKey ? "Use sua chave de acesso para abrir a mesa de vetorização." : "Abra sua área de trabalho."}
    </p>
    {error && <Alert severity="error">{error}</Alert>}
    {needsKey ? (
      <form className="landing-login-form" onSubmit={signIn}>
        <TextField autoFocus required fullWidth name="access_key" label="Chave de acesso"
          type="password" autoComplete="current-password" disabled={busy} />
        <Button type="submit" variant="contained" disabled={busy}>
          {busy ? "Entrando…" : "Entrar"} <ArrowRightIcon size={16} aria-hidden="true" />
        </Button>
      </form>
    ) : error ? (
      <Button type="button" variant="outlined" onClick={() => {
        setError("");
        setAttempt((current) => current + 1);
      }}>Tentar novamente</Button>
    ) : <p className="caption-2" role="status">Verificando sessão…</p>}
  </Dialog>;
}
