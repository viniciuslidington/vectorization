import Button from "@mui/material/Button";
import Alert from "@mui/material/Alert";
import LinearProgress from "@mui/material/LinearProgress";
import { useEffect, useId, useRef } from "react";
import { isActive } from "../../../lib/api";
import type { Job } from "../../../lib/api";
import { issueText, resultIssue, statusText } from "./labels";

const percent = new Intl.NumberFormat("pt-BR", { style: "percent", maximumFractionDigits: 1 });

export function ProcessingDialog({ job, open, busy, error, pollError, rasterInput, retry, cancel, back, minimize, afterClose }: {
  job: Job | null;
  open: boolean;
  busy: boolean;
  error: string;
  pollError: string;
  rasterInput: boolean;
  retry: () => void;
  cancel: () => void;
  back: () => void;
  minimize: () => void;
  afterClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const titleId = useId();
  const descriptionId = useId();
  const active = isActive(job?.status);
  const cancelled = job?.status === "cancelled";
  const issues = job?.regions.flatMap((region) => {
    const issue = resultIssue(region);
    return issue ? [issue] : [];
  }) ?? [];
  if (job?.issue) issues.unshift(job.issue);
  const reviewBoundaries = issues.some((issue) => issue.code === "DETECTION_AMBIGUOUS");
  const qualityFailed = issues.some((issue) => issue.code === "QUALITY_GATE_FAILED");
  const metrics = job?.regions.find((region) => resultIssue(region)?.code === "QUALITY_GATE_FAILED")?.outcome.report?.metrics;
  const similarity = metrics?.find((metric) => metric.name === "ssim");
  const topology = metrics?.find((metric) => metric.name === "topology");
  let similarityMessage = "";
  if (similarity?.value != null && similarity.limit && similarity.value < similarity.limit.bound) {
    const actual = percent.format(similarity.value);
    const minimum = percent.format(similarity.limit.bound);
    similarityMessage = actual === minimum ? `A semelhança visual ficou abaixo do mínimo de ${minimum}.`
      : `Semelhança visual de ${actual}. O mínimo é ${minimum}.`;
  }
  const messages = [...new Set(issues.map(issueText))];
  const heading = active ? "Vetorizando sua seleção" : cancelled ? "Vetorização cancelada"
    : reviewBoundaries ? "Seu logo precisa de ajuste"
    : qualityFailed ? "O SVG precisa de revisão" : "Não foi possível vetorizar";

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open) {
      if (!element.open) element.showModal();
      title.current?.focus();
    } else if (element.open) {
      element.close();
    }
  }, [active, open]);

  return <dialog ref={dialog} className="processing-dialog" aria-labelledby={titleId} aria-describedby={descriptionId}
    onClose={afterClose} onCancel={(event) => {
      event.preventDefault();
      minimize();
    }}>
    {job && <>
      <h2 id={titleId} ref={title} tabIndex={-1} className="heading-5">
        {heading}
      </h2>
      <p id={descriptionId} className="body-3">
        {active ? "O editor está preparando os logos e comparando o resultado com o arquivo original."
          : cancelled ? "Volte à seleção para ajustar as regiões ou iniciar outra tentativa."
          : "Nenhum logo ficou disponível para baixar nesta tentativa."}
      </p>
      <div className="processing-progress">
        <p className="caption-2" role="status">{statusText(job.status)} · {job.finished} de {job.total} regiões</p>
        <LinearProgress aria-label="Regiões processadas" variant="determinate"
          value={job.total ? job.finished / job.total * 100 : 0} />
      </div>
      {!active && messages.length > 0 && <ul className="caption-2 processing-issues">
        {messages.map((message) => <li key={message}>{message}</li>)}
      </ul>}
      {!active && reviewBoundaries && <div className="processing-guidance caption-2">
        <p>Volte aos ajustes e confira se o recorte inclui o logo inteiro e deixa outros elementos de fora.</p>
        {rasterInput && <p>Se o fundo já faz parte da imagem, tente <strong>Manter fundo</strong> ou envie um PNG com transparência.</p>}
      </div>}
      {!active && qualityFailed && <div className="processing-guidance caption-2">
        {similarityMessage && <p>{similarityMessage}</p>}
        {topology?.value === 0 && <p>O traçado alterou partes conectadas ou vazios do desenho original.</p>}
        {topology?.value === null && <p>A geometria do recorte não pôde ser verificada.</p>}
        <p>Tente um recorte mais específico ou envie uma versão com mais definição.</p>
      </div>}
      {(error || pollError) && <Alert severity="error" variant="outlined">{error || pollError}</Alert>}
      <div className="button-group">
        <Button type="button" variant="text" onClick={minimize}>
          {active ? "Acompanhar em segundo plano" : "Fechar"}
        </Button>
        {active ? <>
          {pollError && <Button type="button" variant="contained" disabled={busy} onClick={retry}>Retomar consulta</Button>}
          <Button type="button" variant="outlined" disabled={busy} onClick={cancel}>Cancelar vetorização</Button>
        </> : <Button type="button" variant="contained" disabled={busy} onClick={back}>Voltar aos ajustes</Button>}
      </div>
    </>}
  </dialog>;
}
