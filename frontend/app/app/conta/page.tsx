"use client";

import Button from "@mui/material/Button";
import Divider from "@mui/material/Divider";
import Paper from "@mui/material/Paper";
import TextField from "@mui/material/TextField";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { appCopy } from "../../../content/app.pt-BR";
import { useLogout, useLogoutAll, useSession } from "../../../lib/api/session";
import { ConfirmDialog, PageHeader, StatusBadge, UsageMeter, useToast } from "../../../ui";

export default function ContaPage() {
  const router = useRouter();
  const session = useSession();
  const logout = useLogout();
  const logoutAll = useLogoutAll();
  const { showToast } = useToast();

  const user = session.data?.user;
  const [displayName, setDisplayName] = useState(user?.display_name ?? "");
  const [confirmLogoutAll, setConfirmLogoutAll] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);

  return (
    <div style={{ display: "grid", gap: "1.5rem" }}>
      <PageHeader title={appCopy.account.title} description={appCopy.account.subtitle} />

      <Paper sx={{ p: 5, display: "grid", gap: 4 }}>
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 2 }}>
          <h2 className="title-3">{appCopy.account.profileHeading}</h2>
          <StatusBadge
            status={user?.email_verified ? "approved" : "review"}
            label={user?.email_verified ? appCopy.account.verifiedLabel : appCopy.account.unverifiedLabel}
          />
        </div>

        <div style={{ display: "grid", gap: "1rem", maxWidth: "28rem" }}>
          <TextField
            label={appCopy.account.emailLabel}
            value={user?.email ?? ""}
            disabled
            fullWidth
          />
          <TextField
            label={appCopy.account.nameLabel}
            value={displayName}
            onChange={(event) => setDisplayName(event.target.value)}
            fullWidth
          />
          <div>
            <Button
              type="button"
              variant="contained"
              onClick={() =>
                showToast({
                  message: "Atualização de perfil será conectada a PATCH /v2/me na Fase F4b.",
                  severity: "info",
                })
              }
            >
              {appCopy.account.saveProfile}
            </Button>
          </div>
        </div>
      </Paper>

      <Paper sx={{ p: 5, display: "grid", gap: 4 }}>
        <h2 className="title-3">{appCopy.account.securityHeading}</h2>
        <div style={{ display: "grid", gap: "0.75rem" }}>
          <p className="body-2">
            {user?.has_password ? appCopy.account.passwordStatusSet : appCopy.account.passwordStatusUnset}
          </p>
          <p className="caption-2">
            {appCopy.account.googleHeading}:{" "}
            {user?.providers.includes("google")
              ? appCopy.account.googleLinked
              : appCopy.account.googleUnlinked}
          </p>
        </div>

        <Divider />

        <div style={{ display: "grid", gap: "0.75rem" }}>
          <h3 className="title-4">{appCopy.account.sessionsHeading}</h3>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem" }}>
            <Button
              type="button"
              variant="outlined"
              disabled={logout.isPending}
              onClick={async () => {
                await logout.mutateAsync();
                router.replace("/entrar");
              }}
            >
              {appCopy.account.signOutDevice}
            </Button>
            <Button
              type="button"
              variant="outlined"
              color="error"
              disabled={logoutAll.isPending}
              onClick={() => setConfirmLogoutAll(true)}
            >
              {appCopy.account.signOutAll}
            </Button>
          </div>
        </div>
      </Paper>

      <Paper sx={{ p: 5, display: "grid", gap: 4 }}>
        <h2 className="title-3">{appCopy.account.usageHeading}</h2>
        <UsageMeter label={appCopy.home.usageRegionsLabel} used={0} limit={50} />
      </Paper>

      <Paper sx={{ p: 5, display: "grid", gap: 4 }}>
        <h2 className="title-3">{appCopy.account.dataHeading}</h2>
        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem" }}>
          <Button
            type="button"
            variant="outlined"
            onClick={() =>
              showToast({
                message: "Exportação de dados (GET /v2/me/export) será conectada na Fase F4b.",
                severity: "info",
              })
            }
          >
            {appCopy.account.exportData}
          </Button>
          <Button
            type="button"
            variant="outlined"
            color="error"
            onClick={() => setConfirmDelete(true)}
          >
            {appCopy.account.deleteAccount}
          </Button>
        </div>
      </Paper>

      <ConfirmDialog
        open={confirmLogoutAll}
        title={appCopy.account.signOutAllConfirmTitle}
        description={appCopy.account.signOutAllConfirmBody}
        confirmLabel={appCopy.account.signOutAll}
        destructive
        busy={logoutAll.isPending}
        onCancel={() => setConfirmLogoutAll(false)}
        onConfirm={async () => {
          setConfirmLogoutAll(false);
          await logoutAll.mutateAsync();
          router.replace("/entrar");
        }}
      />

      <ConfirmDialog
        open={confirmDelete}
        title={appCopy.account.deleteConfirmTitle}
        description={appCopy.account.deleteConfirmBody}
        confirmLabel={appCopy.account.deleteAccount}
        destructive
        confirmMatchValue={user?.email || "confirmar"}
        confirmMatchLabel={appCopy.account.deleteInputLabel}
        onCancel={() => setConfirmDelete(false)}
        onConfirm={() => {
          setConfirmDelete(false);
          showToast({
            message: "Exclusão de conta (DELETE /v2/me) será conectada na Fase F4b.",
            severity: "info",
          });
        }}
      />
    </div>
  );
}
