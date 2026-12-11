"use client";

import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogContentText from "@mui/material/DialogContentText";
import DialogTitle from "@mui/material/DialogTitle";
import TextField from "@mui/material/TextField";
import { useId, useState } from "react";
import type { ReactNode } from "react";
import { uiCopy } from "../content/ui.pt-BR";

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel = uiCopy.confirmDialog.confirm,
  cancelLabel = uiCopy.confirmDialog.cancel,
  destructive = false,
  busy = false,
  confirmMatchValue,
  confirmMatchLabel,
  onCancel,
  onConfirm,
  children,
}: {
  open: boolean;
  title: string;
  description: string;
  confirmLabel?: string;
  cancelLabel?: string;
  destructive?: boolean;
  busy?: boolean;
  confirmMatchValue?: string;
  confirmMatchLabel?: string;
  onCancel: () => void;
  onConfirm: () => void;
  children?: ReactNode;
}) {
  const [typed, setTyped] = useState("");
  const titleId = useId();
  const descriptionId = useId();
  const matchRequired = Boolean(confirmMatchValue);
  const canConfirm = !busy && (!matchRequired || typed.trim() === confirmMatchValue);

  return (
    <Dialog
      open={open}
      onClose={() => {
        if (!busy) {
          setTyped("");
          onCancel();
        }
      }}
      fullWidth
      maxWidth="xs"
      aria-labelledby={titleId}
      aria-describedby={descriptionId}
    >
      <DialogTitle id={titleId}>{title}</DialogTitle>
      <DialogContent sx={{ display: "grid", gap: 3 }}>
        <DialogContentText id={descriptionId}>{description}</DialogContentText>
        {matchRequired ? (
          <TextField
            fullWidth
            label={confirmMatchLabel ?? confirmMatchValue}
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            disabled={busy}
            autoFocus
          />
        ) : null}
        {children}
      </DialogContent>
      <DialogActions sx={{ px: 6, pb: 5, gap: 2 }}>
        <Button
          type="button"
          variant="outlined"
          disabled={busy}
          onClick={() => {
            setTyped("");
            onCancel();
          }}
        >
          {cancelLabel}
        </Button>
        <Button
          type="button"
          variant="contained"
          color={destructive ? "error" : "primary"}
          disabled={!canConfirm}
          onClick={() => {
            setTyped("");
            onConfirm();
          }}
        >
          {busy ? uiCopy.confirmDialog.processing : confirmLabel}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
