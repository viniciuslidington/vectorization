"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import LinearProgress from "@mui/material/LinearProgress";
import Paper from "@mui/material/Paper";
import { ArrowClockwiseIcon, ArrowLeftIcon, StopIcon } from "@phosphor-icons/react/ssr";
import { useEffect, useRef } from "react";
import type { JobDetailView, JobStage } from "../../../lib/api/types";

const STAGE_LABELS: Record<JobStage, string> = {
  isolating: "Separando o logo",
  extracting: "Extraindo vetor",
  tracing: "Vetorizando",
  evaluating: "Conferindo qualidade",
};

export function ProcessingPanel({
  job,
  pollError,
  cancelling,
  onRetryPoll,
  onCancel,
  onBackToEdit,
}: {
  job: JobDetailView;
  pollError?: string;
  cancelling: boolean;
  onRetryPoll: () => void;
  onCancel: () => void;
  onBackToEdit: () => void;
}) {
  const prevStatusRef = useRef(job.status);

  useEffect(() => {
    const prev = prevStatusRef.current;
    prevStatusRef.current = job.status;
    const isActive = job.status === "queued" || job.status === "running";
    const wasActive = prev === "queued" || prev === "running";

    if (wasActive && !isActive && typeof document !== "undefined" && document.hidden) {
      document.title = "Concluído · Logo Vectorization";
      if (typeof Notification !== "undefined" && Notification.permission === "granted") {
        new Notification("Vetorização concluída", {
          body: `${job.finished} de ${job.total} regiões processadas.`,
        });
      }
    }
  }, [job.finished, job.status, job.total]);

  const progress = job.total > 0 ? Math.round((job.finished / job.total) * 100) : 0;
  const stageLabel = job.stage ? STAGE_LABELS[job.stage] : job.status === "queued" ? "Na fila" : "Preparando regiões";
  const isActive = job.status === "queued" || job.status === "running";

  return (
    <Paper component="section" className="panel" aria-label="Processamento" sx={{ p: 5, display: "grid", gap: 3 }}>
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: "1rem" }}>
        <div>
          <h2 className="title-3">Vetorizando sua seleção</h2>
          <p className="body-3" role="status">
            {stageLabel} · {job.finished} de {job.total} regiões
          </p>
        </div>

        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem" }}>
          {isActive ? (
            <Button type="button" variant="outlined" color="error" disabled={cancelling} onClick={onCancel}>
              <StopIcon size={16} aria-hidden="true" />
              {cancelling ? "Cancelando…" : "Cancelar"}
            </Button>
          ) : (
            <Button type="button" variant="outlined" onClick={onBackToEdit}>
              <ArrowLeftIcon size={16} aria-hidden="true" />
              Voltar aos ajustes
            </Button>
          )}
        </div>
      </div>

      <LinearProgress
        variant={job.total > 0 ? "determinate" : "indeterminate"}
        value={progress}
        aria-label="Progresso da vetorização"
      />

      {pollError ? (
        <Alert
          severity="warning"
          action={
            <Button type="button" color="inherit" size="small" onClick={onRetryPoll}>
              <ArrowClockwiseIcon size={14} aria-hidden="true" />
              Retomar consulta
            </Button>
          }
        >
          {pollError}
        </Alert>
      ) : null}

      {job.error_message && !isActive ? <Alert severity="error">{job.error_message}</Alert> : null}

      <p className="caption-2">
        Você pode continuar navegando enquanto o processamento termina em segundo plano.
      </p>
    </Paper>
  );
}
