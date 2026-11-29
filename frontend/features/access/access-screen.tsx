"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import IconButton from "@mui/material/IconButton";
import InputAdornment from "@mui/material/InputAdornment";
import TextField from "@mui/material/TextField";
import { ArrowRightIcon, EyeIcon, EyeSlashIcon, StackIcon } from "@phosphor-icons/react/ssr";
import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { ApiError, body, json, request, requestErrorMessage } from "../../lib/api";
import { Workbench } from "../editor/workbench";
import "./access.css";

type Session = { required: boolean; email: string | null };
const sessionPath = "/v1/auth/session";

export function AccessScreen() {
  const [session, setSession] = useState<Session | null>(null);
  const [statusError, setStatusError] = useState("");
  const [probe, setProbe] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    void json<Session>(sessionPath, undefined, { signal: controller.signal }).then((value) => {
      if (!controller.signal.aborted) setSession(value);
    }, () => {
      if (!controller.signal.aborted) setStatusError("Não foi possível verificar o acesso. Tente novamente.");
    });
    return () => controller.abort();
  }, [probe]);

  useEffect(() => {
    function expired() {
      setSession((current) => current?.required ? { required: true, email: null } : current);
    }
    window.addEventListener("vectorization:sign-in-required", expired);
    return () => window.removeEventListener("vectorization:sign-in-required", expired);
  }, []);

  if (!session) {
    return <main className="access-wait">
      {statusError ? <>
        <Alert severity="error">{statusError}</Alert>
        <Button onClick={() => { setStatusError(""); setProbe((current) => current + 1); }}>Tentar novamente</Button>
      </> : <p role="status" className="body-3">Verificando acesso…</p>}
    </main>;
  }
  if (session.required && !session.email) return <SignIn onSignIn={(email) => setSession({ required: true, email })} />;
  return <Workbench account={session.email} signOut={session.required ? async () => {
    await request(sessionPath, undefined, { method: "DELETE" });
    setSession({ required: true, email: null });
  } : undefined} />;
}

function SignIn({ onSignIn }: { onSignIn: (email: string) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [showPassword, setShowPassword] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const data = new FormData(event.currentTarget);
    setError("");
    setBusy(true);
    try {
      const result = await json<{ email: string }>(sessionPath, undefined, body({
        email: data.get("email"),
        password: data.get("password"),
      }, "POST"));
      onSignIn(result.email);
    } catch (cause) {
      setError(cause instanceof ApiError && cause.code === "INVALID_CREDENTIALS"
        ? "Confira o usuário e a senha e tente de novo." : requestErrorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  return <main className="access-page" aria-labelledby="sign-in-heading">
    <div className="access-cover">
      <div className="access-brand title-3"><span className="brand-mark"><StackIcon size={24} aria-hidden="true" /></span> Mesa de vetorização</div>
      <div className="vector-illustration" aria-hidden="true">
        <div className="vector-orbit vector-orbit-back" />
        <div className="vector-orbit vector-orbit-front" />
        <div className="vector-node vector-node-top" />
        <div className="vector-node vector-node-left" />
        <div className="vector-node vector-node-right" />
        <div className="vector-node vector-node-bottom" />
      </div>
      <p className="heading-3">Do arquivo à arte vetorial.</p>
    </div>
    <section className="access-form-panel">
      <div className="access-brand access-mobile-brand title-3"><span className="brand-mark"><StackIcon size={24} aria-hidden="true" /></span> Mesa de vetorização</div>
      <form className="access-form" onSubmit={(event) => void submit(event)} aria-busy={busy}>
        <div>
          <h1 id="sign-in-heading" className="heading-3">Entrar na mesa</h1>
          <p className="body-3">Acesse seu espaço para vetorizar e exportar arquivos.</p>
        </div>
        {error && <Alert severity="error" variant="outlined">{error}</Alert>}
        <TextField name="email" label="Usuário ou e-mail" type="text" autoComplete="username" required disabled={busy} fullWidth
          slotProps={{ htmlInput: { maxLength: 254 } }} />
        <TextField name="password" label="Senha" type={showPassword ? "text" : "password"} autoComplete="current-password" required disabled={busy} fullWidth
          slotProps={{ htmlInput: { maxLength: 1024 }, input: {
            endAdornment: <InputAdornment position="end"><IconButton type="button" size="small" disabled={busy}
              aria-label={showPassword ? "Ocultar senha" : "Mostrar senha"}
              onClick={() => setShowPassword(!showPassword)}>
              {showPassword ? <EyeSlashIcon size={20} /> : <EyeIcon size={20} />}
            </IconButton></InputAdornment>,
          } }} />
        <Button type="submit" size="large" variant="contained" disabled={busy} endIcon={<ArrowRightIcon size={18} aria-hidden="true" />}>
          {busy ? "Entrando…" : "Entrar"}
        </Button>
      </form>
    </section>
  </main>;
}
