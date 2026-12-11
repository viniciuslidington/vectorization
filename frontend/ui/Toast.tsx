"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import Snackbar from "@mui/material/Snackbar";
import { createContext, useCallback, useContext, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { uiCopy } from "../content/ui.pt-BR";

export type ToastSeverity = "info" | "success" | "warning" | "error";

export type ToastOptions = {
  message: string;
  severity?: ToastSeverity;
  durationMs?: number;
  actionLabel?: string;
  onAction?: () => void;
};

type ToastState = ToastOptions & { id: number; open: boolean };

const ToastContext = createContext<{ showToast: (options: ToastOptions) => void } | null>(null);

export function Toast({
  open,
  message,
  severity = "info",
  durationMs = 6000,
  actionLabel,
  onAction,
  onClose,
}: ToastOptions & {
  open: boolean;
  onClose: () => void;
}) {
  return (
    <Snackbar
      open={open}
      autoHideDuration={durationMs}
      onClose={(_event, reason) => {
        if (reason === "clickaway") return;
        onClose();
      }}
      anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
    >
      <Alert
        severity={severity}
        variant="filled"
        onClose={onClose}
        closeText={uiCopy.toast.close}
        action={
          actionLabel && onAction ? (
            <Button
              color="inherit"
              size="small"
              onClick={() => {
                onAction();
                onClose();
              }}
            >
              {actionLabel}
            </Button>
          ) : undefined
        }
      >
        {message}
      </Alert>
    </Snackbar>
  );
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<ToastState | null>(null);

  const showToast = useCallback((options: ToastOptions) => {
    setToast({ ...options, id: Date.now(), open: true });
  }, []);

  const value = useMemo(() => ({ showToast }), [showToast]);

  return (
    <ToastContext.Provider value={value}>
      {children}
      {toast ? (
        <Toast
          key={toast.id}
          open={toast.open}
          message={toast.message}
          severity={toast.severity}
          durationMs={toast.durationMs}
          actionLabel={toast.actionLabel}
          onAction={toast.onAction}
          onClose={() => setToast((current) => (current ? { ...current, open: false } : null))}
        />
      ) : null}
    </ToastContext.Provider>
  );
}

export function useToast() {
  const context = useContext(ToastContext);
  if (!context) {
    return {
      showToast: () => {},
    };
  }
  return context;
}
