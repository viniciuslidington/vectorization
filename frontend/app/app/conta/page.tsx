"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import Divider from "@mui/material/Divider";
import Paper from "@mui/material/Paper";
import TextField from "@mui/material/TextField";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { appCopy } from "../../../content/app.pt-BR";
import { PasswordStrength } from "../../../features/auth/password-strength";
import { apiBaseUrl, googleOAuthStartUrl, V2ApiError } from "../../../lib/api/client";
import {
  useChangePassword,
  useDeleteAccount,
  useProfile,
  useRevokeSession,
  useSessions,
  useUnlinkGoogle,
  useUsage,
} from "../../../lib/api/hooks";
import { useLogout, useLogoutAll, useResendVerification } from "../../../lib/api/session";
import { ConfirmDialog, PageHeader, StatusBadge, UsageMeter, useToast } from "../../../ui";

export default function ContaPage() {
  const router = useRouter();
  const profile = useProfile();
  const usage = useUsage();
  const sessions = useSessions();
  const revokeSession = useRevokeSession();
  const changePassword = useChangePassword();
  const unlinkGoogle = useUnlinkGoogle();
  const deleteAccount = useDeleteAccount();
  const resendVerification = useResendVerification();
  const logout = useLogout();
  const logoutAll = useLogoutAll();
  const { showToast } = useToast();

  const user = profile.data;
  const [displayName, setDisplayName] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [deletePassword, setDeletePassword] = useState("");
  const [confirmLogoutAll, setConfirmLogoutAll] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);

  useEffect(() => {
    if (user) {
      setDisplayName(user.display_name ?? "");
    }
  }, [user]);

  const googleLinked = Boolean(user?.providers.includes("google"));
  const storageUsedMiB = Math.round(((usage.data?.storage_bytes_used ?? 0) / (1024 * 1024)) * 10) / 10;
  const storageLimitMiB = Math.max(1, Math.round((usage.data?.storage_bytes_limit ?? 200 * 1024 * 1024) / (1024 * 1024)));

  async function handleSaveProfile(event: React.FormEvent) {
    event.preventDefault();
    try {
      await profile.updateProfile.mutateAsync({ display_name: displayName.trim() });
      showToast({ message: "Perfil atualizado.", severity: "success" });
    } catch (cause) {
      showToast({
        message: cause instanceof V2ApiError ? cause.message : "Não foi possível atualizar o perfil.",
        severity: "error",
      });
    }
  }

  async function handlePasswordSubmit(event: React.FormEvent) {
    event.preventDefault();
    try {
      await changePassword.mutateAsync({
        current_password: currentPassword,
        new_password: newPassword,
      });
      setCurrentPassword("");
      setNewPassword("");
      showToast({ message: "Senha atualizada com sucesso.", severity: "success" });
    } catch (cause) {
      showToast({
        message: cause instanceof V2ApiError ? cause.message : "Não foi possível atualizar a senha.",
        severity: "error",
      });
    }
  }

  async function handleUnlinkGoogle() {
    try {
      await unlinkGoogle.mutateAsync();
      showToast({ message: "Conta Google desvinculada.", severity: "success" });
    } catch (cause) {
      showToast({
        message: cause instanceof V2ApiError ? cause.message : "Não foi possível desvincular o Google.",
        severity: "error",
      });
    }
  }

  function handleExportPersonalData() {
    const anchor = document.createElement("a");
    anchor.href = `${apiBaseUrl()}/v2/me/export`;
    anchor.download = "meus-dados-vetoriza.json";
    anchor.rel = "noopener";
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
  }

  async function handleConfirmDelete() {
    try {
      await deleteAccount.mutateAsync({
        password: user?.has_password ? deletePassword : null,
      });
      setConfirmDelete(false);
      router.replace("/");
    } catch (cause) {
      showToast({
        message: cause instanceof V2ApiError ? cause.message : "Não foi possível excluir a conta.",
        severity: "error",
      });
    }
  }

  return (
    <div style={{ display: "grid", gap: "1.5rem" }}>
      <PageHeader title={appCopy.account.title} description={appCopy.account.subtitle} />

      <Paper sx={{ p: 5, display: "grid", gap: 4 }}>
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 2 }}>
          <h2 className="title-3">{appCopy.account.profileHeading}</h2>
          <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
            <StatusBadge
              status={user?.email_verified ? "approved" : "review"}
              label={user?.email_verified ? appCopy.account.verifiedLabel : appCopy.account.unverifiedLabel}
            />
            {user && !user.email_verified ? (
              <Button
                type="button"
                size="small"
                variant="outlined"
                disabled={resendVerification.isPending}
                onClick={async () => {
                  try {
                    await resendVerification.mutateAsync();
                    showToast({ message: "Email de verificação reenviado.", severity: "success" });
                  } catch (cause) {
                    showToast({
                      message: cause instanceof V2ApiError ? cause.message : "Não foi possível reenviar o email.",
                      severity: "error",
                    });
                  }
                }}
              >
                Reenviar confirmação
              </Button>
            ) : null}
          </div>
        </div>

        <form onSubmit={(event) => void handleSaveProfile(event)} style={{ display: "grid", gap: "1rem", maxWidth: "28rem" }}>
          <TextField label={appCopy.account.emailLabel} value={user?.email ?? ""} disabled fullWidth />
          <TextField
            label={appCopy.account.nameLabel}
            value={displayName}
            onChange={(event) => setDisplayName(event.target.value)}
            fullWidth
          />
          <div>
            <Button type="submit" variant="contained" disabled={profile.updateProfile.isPending}>
              {profile.updateProfile.isPending ? "Salvando…" : appCopy.account.saveProfile}
            </Button>
          </div>
        </form>
      </Paper>

      <Paper sx={{ p: 5, display: "grid", gap: 4 }}>
        <h2 className="title-3">{appCopy.account.securityHeading}</h2>

        <form onSubmit={(event) => void handlePasswordSubmit(event)} style={{ display: "grid", gap: "1rem", maxWidth: "28rem" }}>
          <p className="body-2">
            {user?.has_password ? appCopy.account.passwordStatusSet : appCopy.account.passwordStatusUnset}
          </p>
          {user?.has_password ? (
            <TextField
              type="password"
              label="Senha atual"
              autoComplete="current-password"
              value={currentPassword}
              onChange={(event) => setCurrentPassword(event.target.value)}
              required
              fullWidth
            />
          ) : null}
          <TextField
            type="password"
            label={user?.has_password ? "Nova senha" : "Definir senha"}
            autoComplete="new-password"
            value={newPassword}
            onChange={(event) => setNewPassword(event.target.value)}
            required
            fullWidth
          />
          <PasswordStrength password={newPassword} />
          <div>
            <Button
              type="submit"
              variant="outlined"
              disabled={changePassword.isPending || newPassword.length < 10 || (Boolean(user?.has_password) && !currentPassword)}
            >
              {changePassword.isPending ? "Salvando senha…" : user?.has_password ? "Alterar senha" : "Definir senha"}
            </Button>
          </div>
        </form>

        <Divider />

        <div style={{ display: "grid", gap: "0.75rem" }}>
          <h3 className="title-4">{appCopy.account.googleHeading}</h3>
          <p className="caption-2">
            {googleLinked ? appCopy.account.googleLinked : appCopy.account.googleUnlinked}
          </p>
          <div>
            {googleLinked ? (
              <Button
                type="button"
                variant="outlined"
                color="warning"
                disabled={unlinkGoogle.isPending}
                onClick={() => void handleUnlinkGoogle()}
              >
                Desvincular Google
              </Button>
            ) : (
              <Button component="a" href={googleOAuthStartUrl("/app/conta")} variant="outlined">
                Vincular conta Google
              </Button>
            )}
          </div>
        </div>

        <Divider />

        <div style={{ display: "grid", gap: "0.75rem" }}>
          <h3 className="title-4">{appCopy.account.sessionsHeading}</h3>
          {(sessions.data?.items ?? []).length > 0 ? (
            <div style={{ display: "grid", gap: "0.5rem" }}>
              {sessions.data?.items.map((item) => (
                <div
                  key={item.id}
                  style={{
                    display: "flex",
                    flexWrap: "wrap",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: "0.75rem",
                    padding: "0.75rem",
                    border: "1px solid var(--mui-palette-divider)",
                    borderRadius: "var(--radius-2, 8px)",
                  }}
                >
                  <div>
                    <p className="body-3">
                      {item.user_agent || "Navegador"} {item.current ? "· Dispositivo atual" : ""}
                    </p>
                    <p className="caption-5">
                      {item.ip_prefix ? `IP ${item.ip_prefix} · ` : ""}
                      Último uso:{" "}
                      {new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short" }).format(
                        new Date(item.last_used_at),
                      )}
                    </p>
                  </div>
                  {!item.current ? (
                    <Button
                      type="button"
                      size="small"
                      variant="outlined"
                      disabled={revokeSession.isPending}
                      onClick={() => void revokeSession.mutateAsync(item.id)}
                    >
                      Encerrar sessão
                    </Button>
                  ) : null}
                </div>
              ))}
            </div>
          ) : null}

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
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 16rem), 1fr))",
            gap: "1rem",
          }}
        >
          <UsageMeter
            label={appCopy.home.usageRegionsLabel}
            used={usage.data?.regions_used ?? 0}
            limit={usage.data?.regions_limit ?? 50}
          />
          <UsageMeter
            label={appCopy.home.usageStorageLabel}
            used={storageUsedMiB}
            limit={storageLimitMiB}
            unit="MiB"
          />
        </div>
      </Paper>

      <Paper sx={{ p: 5, display: "grid", gap: 4 }}>
        <h2 className="title-3">{appCopy.account.dataHeading}</h2>
        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem" }}>
          <Button type="button" variant="outlined" onClick={handleExportPersonalData}>
            {appCopy.account.exportData}
          </Button>
          <Button type="button" variant="outlined" color="error" onClick={() => setConfirmDelete(true)}>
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
        busy={deleteAccount.isPending}
        confirmMatchValue={user?.email || "confirmar"}
        confirmMatchLabel={appCopy.account.deleteInputLabel}
        onCancel={() => {
          setConfirmDelete(false);
          setDeletePassword("");
        }}
        onConfirm={() => void handleConfirmDelete()}
      >
        {user?.has_password ? (
          <TextField
            type="password"
            size="small"
            label="Confirme sua senha atual"
            autoComplete="current-password"
            value={deletePassword}
            onChange={(event) => setDeletePassword(event.target.value)}
            fullWidth
          />
        ) : (
          <Alert severity="info">Confirme seu email acima para agendar a exclusão.</Alert>
        )}
      </ConfirmDialog>
    </div>
  );
}
