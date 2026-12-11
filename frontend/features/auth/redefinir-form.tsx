"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import TextField from "@mui/material/TextField";
import { ArrowRightIcon } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import type { FormEvent } from "react";
import { authCopy } from "../../content/auth.pt-BR";
import { getErrorMessage } from "../../content/errors.pt-BR";
import { V2ApiError } from "../../lib/api/client";
import { useResetPassword } from "../../lib/api/session";
import { PasswordStrength, evaluatePasswordStrength } from "./password-strength";

export function RedefinirForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const token = searchParams.get("token")?.trim() ?? "";

  const reset = useResetPassword();
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");

    if (!evaluatePasswordStrength(password).meetsMinimum || password.length > 128) {
      setError(getErrorMessage("WEAK_PASSWORD"));
      return;
    }

    if (password !== confirmPassword) {
      setError(authCopy.reset.mismatchError);
      return;
    }

    try {
      await reset.mutateAsync({ token, password });
      setDone(true);
      router.replace("/app");
    } catch (cause) {
      if (cause instanceof V2ApiError) {
        setError(cause.message);
      } else {
        setError(getErrorMessage("REQUEST_FAILED"));
      }
    }
  }

  return (
    <>
      <div className="auth-card-header">
        <h1 className="heading-4">{authCopy.reset.title}</h1>
        <p className="body-3">{authCopy.reset.subtitle}</p>
      </div>

      {!token ? (
        <div style={{ display: "grid", gap: "1rem" }}>
          <Alert severity="error">{authCopy.reset.missingTokenError}</Alert>
          <Button component={Link} href="/recuperar-senha" variant="outlined">
            {authCopy.reset.requestNewLink}
          </Button>
        </div>
      ) : done ? (
        <div style={{ display: "grid", gap: "1rem" }}>
          <Alert severity="success">{authCopy.reset.successMessage}</Alert>
          <Button component={Link} href="/app" variant="contained">
            {authCopy.reset.goToApp}
          </Button>
        </div>
      ) : (
        <>
          {error ? <Alert severity="error">{error}</Alert> : null}
          <form className="auth-form" onSubmit={handleSubmit}>
            <div style={{ display: "grid", gap: "0.5rem" }}>
              <TextField
                required
                fullWidth
                type="password"
                name="password"
                label={authCopy.reset.passwordLabel}
                autoComplete="new-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                disabled={reset.isPending}
                slotProps={{ htmlInput: { minLength: 10, maxLength: 128 } }}
              />
              <PasswordStrength password={password} />
            </div>

            <TextField
              required
              fullWidth
              type="password"
              name="confirm_password"
              label={authCopy.reset.confirmLabel}
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(event) => setConfirmPassword(event.target.value)}
              disabled={reset.isPending}
              slotProps={{ htmlInput: { minLength: 10, maxLength: 128 } }}
            />

            <Button
              type="submit"
              variant="contained"
              size="large"
              fullWidth
              disabled={reset.isPending}
            >
              {reset.isPending ? authCopy.reset.submitting : authCopy.reset.submit}
              <ArrowRightIcon size={18} aria-hidden="true" />
            </Button>
          </form>
        </>
      )}
    </>
  );
}
