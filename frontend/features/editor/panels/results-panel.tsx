import Paper from "@mui/material/Paper";
import Button from "@mui/material/Button";
import Select from "@mui/material/Select";
import { CheckCircleIcon, DownloadSimpleIcon } from "@phosphor-icons/react/ssr";
import type { RefObject } from "react";
import { outlinedAsset } from "../../../lib/api";
import type { Job, OutlineStyle, Result, Selection } from "../../../lib/api";
import { BatchPdfExport } from "../export/batch-pdf-export";
import { issueText, resultIssue, statusText } from "./labels";

export function ResultsPanel({ headingRef, job, selection, selectionChanged, mark, compare, exportSized, download, downloadSvg, outlines, setOutline, outlineLoading, outlineError, clear, busy }: {
  headingRef: RefObject<HTMLHeadingElement | null>;
  selectionChanged: boolean;
  job: Job; selection: Selection; mark?: string; compare: (item: Result) => void; exportSized: (item: Result) => void;
  download: (url: string, filename: string) => void; clear: () => void; busy: boolean;
  downloadSvg: (path: string, index: number) => void;
  outlines: ReadonlyMap<string, OutlineStyle>;
  setOutline: (path: string, value: OutlineStyle) => void;
  outlineLoading: string | null;
  outlineError: { path: string; message: string } | null;
}) {
  const regionsById = new Map<string, { page: number; number: number }>();
  const pageCounts = new Map<number, number>();
  for (const region of selection.regions) {
    const number = (pageCounts.get(region.page_index) ?? 0) + 1;
    pageCounts.set(region.page_index, number);
    regionsById.set(region.id, { page: region.page_index + 1, number });
  }
  const bundleUrl = job.bundle_url;
  const pdfUrl = job.pdf_url;

  return <Paper component="section" className="panel results-panel" aria-label="Processamento">
    <div className="panel-head">
      <div><h2 ref={headingRef} tabIndex={-1} className="title-3">Processamento</h2><p className="caption-2" role="status">{statusText(job.status)} · {job.finished} de {job.total} regiões</p></div>
      <div className="button-group">
        {bundleUrl && <Button type="button" variant="outlined" disabled={busy} onClick={() => download(bundleUrl, "logos.zip")}><DownloadSimpleIcon aria-hidden="true" size={16} /> Baixar ZIP</Button>}
        <Button type="button" variant="outlined" disabled={busy} onClick={clear}>
          Remover resultado
        </Button>
      </div>
    </div>
    <div className="results-content">
      {job.issue && <p className="caption-2" role="alert">{issueText(job.issue)}</p>}
      {selectionChanged && <p className="caption-2">Os downloads usam os ajustes da última vetorização. Para aplicar suas alterações, remova o resultado e processe a seleção novamente.</p>}
      <div className="results-layout" data-batch={Boolean(pdfUrl)}>
        {job.regions.length > 0 && <ul className="results-list" aria-label="Resultados por região">
          {job.regions.map((item, index) => {
            const issue = resultIssue(item);
            const region = regionsById.get(item.region_id);
            const label = `result-${item.region_id}`;
            const assetUrl = item.asset_url;
            const outline = assetUrl ? outlines.get(assetUrl) ?? "none" : "none";
            const path = assetUrl ? outlinedAsset(assetUrl, outline) : null;
            const failed = outlineError !== null && outlineError.path === path;
            return <li className="result-row" key={item.region_id} data-active={mark === item.region_id}>
              <div>
                <span id={label} className="title-4">{region ? `Região ${region.number} · Página ${region.page}` : `Resultado ${index + 1}`}</span>
                <p className="result-state caption-2" data-approved={item.outcome.status === "approved"}>
                  {item.outcome.status === "approved" && <CheckCircleIcon size={16} aria-hidden="true" />}
                  {statusText(item.outcome.status)}{issue ? ` · ${issueText(issue)}` : ""}
                </p>
              </div>
              {assetUrl && <>
                <div className="button-group result-actions">
                  <label className="inline-control caption-4">
                    <span id={`${label}-outline`}>Adicionar contorno?</span>
                    <Select native value={outline} disabled={busy}
                      inputProps={{ "aria-labelledby": `${label}-outline ${label}` }}
                      onChange={(event) => setOutline(assetUrl, event.target.value as OutlineStyle)}>
                      <option value="none">Sem contorno</option>
                      <option value="white">Branco</option>
                      <option value="black">Preto</option>
                    </Select>
                  </label>
                  {item.outcome.asset && <Button type="button" variant={mark === item.region_id ? "contained" : "outlined"} aria-describedby={label} onClick={() => exportSized(item)}>Exportar com tamanho</Button>}
                  <Button type="button" variant="outlined" aria-describedby={label} aria-pressed={mark === item.region_id} onClick={() => compare(item)}>Comparar</Button>
                  <Button type="button" variant="outlined" aria-describedby={label} disabled={busy || outlineLoading === path} onClick={() => downloadSvg(assetUrl, index)}>Baixar SVG</Button>
                </div>
                {failed && <p className="result-outline-error caption-2" role="alert">{outlineError.message}</p>}
              </>}
            </li>;
          })}
        </ul>}
        {pdfUrl && <BatchPdfExport key={pdfUrl} url={pdfUrl} busy={busy} download={download} />}
      </div>
    </div>
  </Paper>;
}
