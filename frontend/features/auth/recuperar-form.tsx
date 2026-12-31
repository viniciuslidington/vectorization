"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import TextField from "@mui/material/TextField";
import { ArrowRightIcon } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { useState } from "react";
import type { FormEvent } from "react";
import { authCopy } from "../../content/auth.pt-BR";
import { getErrorMessage } from "../../content/errors.pt-BR";
import { V2ApiError } from "../../lib/api/client";
import { useForgotPassword } from "../../lib/api/session";

export function RecuperarForm() {
  const forgot = useForgotPassword();
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    try {
      await forgot.mutateAsync({ email: email.trim() });
      setSent(true);
    } catch (cause) {
      if (cause instanceof V2ApiError && cause.status === 429) {
        setError(cause.message);
      } else if (cause instanceof V2ApiError && cause.status === 422) {
        setError(cause.message);
      } else if (cause instanceof V2ApiError && cause.status === 0) {
        setError(getErrorMessage("NETWORK_ERROR"));
      } else {
        // Non-enumerating confirmation per UX-03 & AUTH-08
        setSent(true);
      }
    }
  }

  return (
    <>
      <div className="auth-card-header">
        <h1 className="heading-4">{authCopy.forgot.title}</h1>
        <p className="body-3">{authCopy.forgot.subtitle}</p>
      </div>

      {error ? <Alert severity="error">{error}</Alert> : null}
      {sent ? (
        <Alert severity="success">{authCopy.forgot.sentMessage}</Alert>
      ) : (
        <form className="auth-form" onSubmit={handleSubmit}>
          <TextField
            required
            fullWidth
            type="email"
            name="email"
            label={authCopy.forgot.emailLabel}
            autoComplete="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            disabled={forgot.isPending}
          />
          <Button
            type="submit"
            variant="contained"
            size="large"
            fullWidth
            disabled={forgot.isPending}
          >
            {forgot.isPending ? authCopy.forgot.submitting : authCopy.forgot.submit}
            <ArrowRightIcon size={18} aria-hidden="true" />
          </Button>
        </form>
      )}

      <div className="auth-links">
        <Link href="/entrar">{authCopy.forgot.backToLogin}</Link>
      </div>
    </>
  );
}
