"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { authCopy } from "../../content/auth.pt-BR";
import { getErrorMessage } from "../../content/errors.pt-BR";
import { V2ApiError } from "../../lib/api/client";
import { useVerifyEmail } from "../../lib/api/session";

export function VerificarEmailView() {
  const searchParams = useSearchParams();
  const token = searchParams.get("token")?.trim() ?? "";
  const verifyEmail = useVerifyEmail();
  const submittedToken = useRef<string | null>(null);

  const [status, setStatus] = useState<"idle" | "loading" | "success" | "error">(
    token ? "loading" : "error",
  );
  const [errorMessage, setErrorMessage] = useState(
    token ? "" : authCopy.verifyEmail.missingToken,
  );

  useEffect(() => {
    if (!token || submittedToken.current === token) return;
    submittedToken.current = token;
    setStatus("loading");

    verifyEmail
      .mutateAsync({ token })
      .then(() => {
        setStatus("success");
      })
      .catch((cause) => {
        setStatus("error");
        setErrorMessage(
          cause instanceof V2ApiError ? cause.message : getErrorMessage("INVALID_TOKEN"),
        );
      });
  }, [token, verifyEmail]);

  return (
    <>
      <div className="auth-card-header">
        <h1 className="heading-4">{authCopy.verifyEmail.title}</h1>
      </div>

      {status === "loading" ? (
        <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }} role="status">
          <CircularProgress size={20} />
          <span className="body-3">{authCopy.verifyEmail.verifying}</span>
        </div>
      ) : null}

      {status === "success" ? (
        <div style={{ display: "grid", gap: "1rem" }}>
          <Alert severity="success">
            <strong>{authCopy.verifyEmail.successTitle}</strong> — {authCopy.verifyEmail.successBody}
          </Alert>
          <Button component={Link} href="/app" variant="contained" size="large">
            {authCopy.verifyEmail.goToApp}
          </Button>
        </div>
      ) : null}

      {status === "error" ? (
        <div style={{ display: "grid", gap: "1rem" }}>
          <Alert severity="error">
            <strong>{authCopy.verifyEmail.errorTitle}:</strong> {errorMessage}
          </Alert>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem" }}>
            <Button component={Link} href="/app" variant="contained">
              {authCopy.verifyEmail.goToApp}
            </Button>
            <Button component={Link} href="/entrar" variant="outlined">
              {authCopy.verifyEmail.goToLogin}
            </Button>
          </div>
        </div>
      ) : null}
    </>
  );
}
