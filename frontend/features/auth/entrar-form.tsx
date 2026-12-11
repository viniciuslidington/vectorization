"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import TextField from "@mui/material/TextField";
import { ArrowRightIcon } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { authCopy } from "../../content/auth.pt-BR";
import { getErrorMessage } from "../../content/errors.pt-BR";
import { V2ApiError } from "../../lib/api/client";
import { sanitizeReturnTo } from "../../lib/api/redirect";
import { useLogin, useSession } from "../../lib/api/session";
import { GoogleButton } from "./google-button";

export function EntrarForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const safeReturnTo = sanitizeReturnTo(searchParams.get("voltar"), "/app");
  const googleError = searchParams.get("erro") === "google";

  const session = useSession();
  const login = useLogin();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (session.data?.authenticated) {
      router.replace(safeReturnTo);
    }
  }, [session.data?.authenticated, router, safeReturnTo]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    try {
      await login.mutateAsync({ email: email.trim(), password });
      router.replace(safeReturnTo);
    } catch (cause) {
      if (cause instanceof V2ApiError) {
        setError(cause.message);
      } else {
        setError(getErrorMessage("REQUEST_FAILED"));
      }
    }
  }

  const signupHref =
    safeReturnTo !== "/app"
      ? `/cadastro?voltar=${encodeURIComponent(safeReturnTo)}`
      : "/cadastro";

  return (
    <>
      <div className="auth-card-header">
        <h1 className="heading-4">{authCopy.login.title}</h1>
        <p className="body-3">{authCopy.login.subtitle}</p>
      </div>

      {googleError ? <Alert severity="error">{authCopy.login.googleError}</Alert> : null}
      {error ? <Alert severity="error">{error}</Alert> : null}

      <GoogleButton returnTo={safeReturnTo} disabled={login.isPending} />

      <div className="auth-divider" aria-hidden="true">
        <span>{authCopy.divider}</span>
      </div>

      <form className="auth-form" onSubmit={handleSubmit}>
        <TextField
          required
          fullWidth
          type="email"
          name="email"
          label={authCopy.login.emailLabel}
          autoComplete="email"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          disabled={login.isPending}
        />

        <TextField
          required
          fullWidth
          type="password"
          name="password"
          label={authCopy.login.passwordLabel}
          autoComplete="current-password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          disabled={login.isPending}
        />

        <Button
          type="submit"
          variant="contained"
          size="large"
          fullWidth
          disabled={login.isPending}
        >
          {login.isPending ? authCopy.login.submitting : authCopy.login.submit}
          <ArrowRightIcon size={18} aria-hidden="true" />
        </Button>
      </form>

      <div className="auth-links">
        <Link href="/recuperar-senha">{authCopy.login.forgotLink}</Link>
        <span>
          {authCopy.login.noAccountPrompt} <Link href={signupHref}>{authCopy.login.signupLink}</Link>
        </span>
      </div>
    </>
  );
}
