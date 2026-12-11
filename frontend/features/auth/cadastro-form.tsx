"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import TextField from "@mui/material/TextField";
import { ArrowRightIcon } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useId, useState } from "react";
import type { FormEvent } from "react";
import { authCopy } from "../../content/auth.pt-BR";
import { getErrorMessage } from "../../content/errors.pt-BR";
import { V2ApiError } from "../../lib/api/client";
import { sanitizeReturnTo } from "../../lib/api/redirect";
import { useRegister, useSession } from "../../lib/api/session";
import { GoogleButton } from "./google-button";
import { PasswordStrength, evaluatePasswordStrength } from "./password-strength";

export function CadastroForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const safeReturnTo = sanitizeReturnTo(searchParams.get("voltar"), "/app");
  const termsCheckboxId = useId();

  const session = useSession();
  const register = useRegister();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [termsAccepted, setTermsAccepted] = useState(false);
  const [error, setError] = useState("");
  const [emailTaken, setEmailTaken] = useState(false);

  useEffect(() => {
    if (session.data?.authenticated) {
      router.replace(safeReturnTo);
    }
  }, [session.data?.authenticated, router, safeReturnTo]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setEmailTaken(false);

    if (!evaluatePasswordStrength(password).meetsMinimum || password.length > 128) {
      setError(getErrorMessage("WEAK_PASSWORD"));
      return;
    }

    if (!termsAccepted) {
      setError(authCopy.signup.termsRequiredError);
      return;
    }

    try {
      await register.mutateAsync({
        email: email.trim(),
        password,
        display_name: displayName.trim() || undefined,
        terms_accepted: true,
      });
      router.replace(safeReturnTo);
    } catch (cause) {
      if (cause instanceof V2ApiError) {
        if (cause.code === "EMAIL_TAKEN") {
          setEmailTaken(true);
        }
        setError(cause.message);
      } else {
        setError(getErrorMessage("REQUEST_FAILED"));
      }
    }
  }

  const loginHref =
    safeReturnTo !== "/app"
      ? `/entrar?voltar=${encodeURIComponent(safeReturnTo)}`
      : "/entrar";

  return (
    <>
      <div className="auth-card-header">
        <h1 className="heading-4">{authCopy.signup.title}</h1>
        <p className="body-3">{authCopy.signup.subtitle}</p>
      </div>

      {emailTaken ? (
        <Alert severity="warning">
          <div style={{ display: "grid", gap: "0.375rem" }}>
            <span>{authCopy.signup.conflictTitle}</span>
            <span style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem" }}>
              <Link href={loginHref}>{authCopy.signup.conflictLoginLink}</Link>
              <Link href="/recuperar-senha">{authCopy.signup.conflictForgotLink}</Link>
            </span>
          </div>
        </Alert>
      ) : error ? (
        <Alert severity="error">{error}</Alert>
      ) : null}

      <GoogleButton returnTo={safeReturnTo} disabled={register.isPending} />

      <div className="auth-divider" aria-hidden="true">
        <span>{authCopy.divider}</span>
      </div>

      <form className="auth-form" onSubmit={handleSubmit}>
        <TextField
          required
          fullWidth
          type="email"
          name="email"
          label={authCopy.signup.emailLabel}
          autoComplete="email"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          disabled={register.isPending}
        />

        <div style={{ display: "grid", gap: "0.5rem" }}>
          <TextField
            required
            fullWidth
            type="password"
            name="password"
            label={authCopy.signup.passwordLabel}
            autoComplete="new-password"
            helperText={authCopy.signup.passwordHint}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            disabled={register.isPending}
            slotProps={{ htmlInput: { minLength: 10, maxLength: 128 } }}
          />
          <PasswordStrength password={password} />
        </div>

        <TextField
          fullWidth
          type="text"
          name="display_name"
          label={authCopy.signup.nameLabel}
          autoComplete="name"
          value={displayName}
          onChange={(event) => setDisplayName(event.target.value)}
          disabled={register.isPending}
        />

        <label className="auth-terms-row" htmlFor={termsCheckboxId}>
          <input
            id={termsCheckboxId}
            type="checkbox"
            checked={termsAccepted}
            onChange={(event) => setTermsAccepted(event.target.checked)}
            disabled={register.isPending}
          />
          <span>
            {authCopy.signup.termsPrefix}
            <Link href="/termos">{authCopy.signup.termsLink}</Link>
            {authCopy.signup.termsMiddle}
            <Link href="/privacidade">{authCopy.signup.privacyLink}</Link>.
          </span>
        </label>

        <Button
          type="submit"
          variant="contained"
          size="large"
          fullWidth
          disabled={register.isPending}
        >
          {register.isPending ? authCopy.signup.submitting : authCopy.signup.submit}
          <ArrowRightIcon size={18} aria-hidden="true" />
        </Button>
      </form>

      <div className="auth-links">
        <span>
          {authCopy.signup.hasAccountPrompt} <Link href={loginHref}>{authCopy.signup.loginLink}</Link>
        </span>
      </div>
    </>
  );
}
