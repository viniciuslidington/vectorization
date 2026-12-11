"use client";

import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Paper from "@mui/material/Paper";
import { useSelectionHistory } from "../../../lib/api/hooks";
import type { RegionV2 } from "../../../lib/api/types";
import { KeyboardHint } from "../../../ui";

export function HistoryDialog({
  open,
  docId,
  onClose,
  onRestore,
}: {
  open: boolean;
  docId: string | null;
  onClose: () => void;
  onRestore: (revision: number, regions: RegionV2[]) => void;
}) {
  const historyQuery = useSelectionHistory(docId, {
    limit: 20,
    enabled: Boolean(docId) && open,
  });

  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle>Histórico de revisões da seleção</DialogTitle>
      <DialogContent sx={{ display: "grid", gap: 2 }}>
        {historyQuery.isPending ? (
          <p className="body-3">Carregando histórico…</p>
        ) : (historyQuery.data?.items ?? []).length === 0 ? (
          <p className="caption-2">Nenhuma revisão anterior encontrada.</p>
        ) : (
          (historyQuery.data?.items ?? []).map((entry) => (
            <Paper
              key={entry.revision}
              variant="outlined"
              sx={{ p: 3, display: "flex", alignItems: "center", justifyContent: "space-between", gap: 2 }}
            >
              <div>
                <p className="title-4">Revisão {entry.revision}</p>
                <p className="caption-5">
                  {entry.regions.length} região(ões) ·{" "}
                  {new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short" }).format(
                    new Date(entry.created_at),
                  )}
                </p>
              </div>
              <Button
                type="button"
                size="small"
                variant="outlined"
                onClick={() => onRestore(entry.revision, entry.regions)}
              >
                Restaurar
              </Button>
            </Paper>
          ))
        )}
      </DialogContent>
    </Dialog>
  );
}

export function ShortcutsDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="xs">
      <DialogTitle>Atalhos de teclado</DialogTitle>
      <DialogContent sx={{ display: "grid", gap: 2 }}>
        <div style={{ display: "flex", justifyContent: "space-between" }}>
          <span className="body-3">Desfazer ajuste</span>
          <KeyboardHint keys={["Ctrl", "Z"]} />
        </div>
        <div style={{ display: "flex", justifyContent: "space-between" }}>
          <span className="body-3">Refazer ajuste</span>
          <KeyboardHint keys={["Ctrl", "Shift", "Z"]} />
        </div>
        <div style={{ display: "flex", justifyContent: "space-between" }}>
          <span className="body-3">Abrir/fechar atalhos</span>
          <KeyboardHint keys={["?"]} />
        </div>
      </DialogContent>
    </Dialog>
  );
}
