"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import { useEffect, useState } from "react";
import { json, loginRequiredEvent, request, requestErrorMessage } from "../../lib/api";
import { Workbench } from "../editor/workbench";
import type { EditorSession } from "./login-dialog";
import "./editor-access.css";

export function EditorAccess() {
  const [session, setSession] = useState<EditorSession>();
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    function returnToLogin() {
      window.location.replace("/?entrar=1");
    }
    json<EditorSession>("/v1/auth/session", undefined, { signal: controller.signal })
      .then((current) => {
        if (current.authenticated || current.mode === "local") setSession(current);
        else returnToLogin();
      })
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) setError(requestErrorMessage(cause));
      });
    window.addEventListener(loginRequiredEvent, returnToLogin);
    return () => {
      controller.abort();
      window.removeEventListener(loginRequiredEvent, returnToLogin);
    };
  }, [attempt]);

  async function signOut() {
    setBusy(true);
    setError("");
    try {
      await request("/v1/auth/logout", undefined, { method: "POST" });
      window.location.replace("/");
    } catch (cause) {
      setError(requestErrorMessage(cause));
      setBusy(false);
    }
  }

  if (!session) return <main className="editor-access">
    <div className="editor-access-panel">
      {error ? <>
        <Alert severity="error">{error}</Alert>
        <Button type="button" variant="outlined" onClick={() => {
          setError("");
          setAttempt((current) => current + 1);
        }}>Tentar novamente</Button>
        <a href="/">Voltar ao início</a>
      </> : <p className="body-3" role="status">Verificando sessão…</p>}
    </div>
  </main>;

  return <>
    {error && <Alert severity="error">{error}</Alert>}
    <Workbench accountAction={session.mode === "hosted"
      ? <Button type="button" disabled={busy} onClick={signOut}>Sair da conta</Button>
      : undefined} />
  </>;
}
