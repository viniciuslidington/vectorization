"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import Paper from "@mui/material/Paper";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { appCopy } from "../../content/app.pt-BR";
import { authCopy } from "../../content/auth.pt-BR";
import { V2ApiError } from "../../lib/api/client";
import { useUsage } from "../../lib/api/hooks";
import { buildLoginRedirectUrl } from "../../lib/api/redirect";
import { useLogout, useResendVerification, useSession } from "../../lib/api/session";
import { AppShell } from "../../ui/AppShell";
import { useToast } from "../../ui/Toast";

/** These pages list the whole plan usage, so the sidebar does not repeat it. */
const PAGES_WITH_FULL_USAGE = new Set(["/app", "/app/conta"]);

export function AppGuard({ children }: { children: ReactNode }) {
  const pathname = usePathname() ?? "/app";
  const router = useRouter();
  const isDevShowcase = pathname.startsWith("/app/dev");

  const session = useSession({ enabled: !isDevShowcase });
  const usage = useUsage({ enabled: !isDevShowcase && Boolean(session.data?.authenticated) });
  const logout = useLogout();
  const resend = useResendVerification();
  const { showToast } = useToast();
  const [resent, setResent] = useState(false);

  useEffect(() => {
    if (isDevShowcase || logout.isPending || logout.isSuccess) return;
    if (session.data && !session.data.authenticated) {
      const search = typeof window !== "undefined" ? window.location.search : "";
      router.replace(buildLoginRedirectUrl(`${pathname}${search}`));
    }
  }, [isDevShowcase, logout.isPending, logout.isSuccess, pathname, router, session.data]);

  if (isDevShowcase) {
    return (
      <AppShell
        user={{ email: "dev@vetoriza.app", displayName: "Design System" }}
        usage={{ label: appCopy.home.usageRegionsLabel, used: 14, limit: 50 }}
        onSignOut={() => router.push("/")}
      >
        {children}
      </AppShell>
    );
  }

  if (session.isPending) {
    return (
      <main
        style={{
          minHeight: "100svh",
          display: "grid",
          placeItems: "center",
          padding: "1.5rem",
        }}
      >
        <div className="ui-loading" role="status">
          <CircularProgress size={18} />
          <span className="body-3">{appCopy.sessionLoading}</span>
        </div>
      </main>
    );
  }

  if (session.isError) {
    return (
      <main
        style={{
          minHeight: "100svh",
          display: "grid",
          placeItems: "center",
          padding: "1.5rem",
        }}
      >
        <Paper sx={{ p: 6, maxWidth: "26rem", display: "grid", gap: 3 }}>
          <Alert severity="error">
            {session.error instanceof V2ApiError ? session.error.message : appCopy.sessionError}
          </Alert>
          <Button type="button" variant="outlined" onClick={() => void session.refetch()}>
            {appCopy.retry}
          </Button>
        </Paper>
      </main>
    );
  }

  if (!session.data?.authenticated || !session.data.user) {
    return (
      <main
        style={{
          minHeight: "100svh",
          display: "grid",
          placeItems: "center",
          padding: "1.5rem",
        }}
      >
        <p className="body-3" role="status">
          {appCopy.sessionLoading}
        </p>
      </main>
    );
  }

  const user = session.data.user;
  const unverifiedBanner = !user.email_verified ? (
    <Alert
      severity="warning"
      action={
        <Button
          type="button"
          color="inherit"
          size="small"
          disabled={resend.isPending || resent}
          onClick={async () => {
            try {
              await resend.mutateAsync();
              setResent(true);
              showToast({ message: authCopy.verificationBanner.resent, severity: "success" });
            } catch (cause) {
              showToast({
                message: cause instanceof V2ApiError ? cause.message : appCopy.sessionError,
                severity: "error",
              });
            }
          }}
        >
          {resend.isPending
            ? authCopy.verificationBanner.resending
            : resent
              ? "Enviado"
              : authCopy.verificationBanner.resend}
        </Button>
      }
    >
      {resent ? authCopy.verificationBanner.resent : authCopy.verificationBanner.message}
    </Alert>
  ) : undefined;

  return (
    <AppShell
      user={{ email: user.email, displayName: user.display_name }}
      usage={
        PAGES_WITH_FULL_USAGE.has(pathname)
          ? undefined
          : {
              label: appCopy.home.usageRegionsLabel,
              used: usage.data?.regions_used ?? 0,
              limit: usage.data?.regions_limit ?? 50,
            }
      }
      banner={unverifiedBanner}
      signingOut={logout.isPending}
      onSignOut={async () => {
        await logout.mutateAsync();
        router.replace("/entrar");
      }}
    >
      {children}
    </AppShell>
  );
}
