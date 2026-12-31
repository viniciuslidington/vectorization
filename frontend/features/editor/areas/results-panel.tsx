"use client";

import Button from "@mui/material/Button";
import { ArrowLeftIcon, DownloadSimpleIcon, EyeIcon, PrinterIcon } from "@phosphor-icons/react/ssr";
import { useState } from "react";
import { apiBaseUrl } from "../../../lib/api/client";
import type { Background, JobDetailView, JobRegionView, PageViewV2, SelectionV2 } from "../../../lib/api/types";
import { StatusBadge, SurfaceSwitch } from "../../../ui";
import { downloadFromUrl } from "../export/download-url";
import { routeText } from "../panels/labels";
import { RegionCrop } from "../panels/region-crop";
import type { ExportTarget } from "./export-drawer";

type ParsedOutcome = {
  route?: string;
  issues: Array<{ code?: string; message?: string }>;
  ssim?: number;
  iou?: number;
  deltaE?: number;
  topologyOk?: boolean;
  provenance: Array<{ key?: string; value?: unknown }>;
};

function parseOutcome(raw: Record<string, unknown>): ParsedOutcome {
  const issues = Array.isArray(raw.issues) ? (raw.issues as Array<{ code?: string; message?: string }>) : [];
  const report = (raw.report && typeof raw.report === "object" ? raw.report : undefined) as
    | Record<string, unknown>
    | undefined;
  const metrics = (report?.metrics && typeof report.metrics === "object" ? report.metrics : undefined) as
    | Record<string, unknown>
    | undefined;
  const asset = (raw.asset && typeof raw.asset === "object" ? raw.asset : undefined) as
    | Record<string, unknown>
    | undefined;
  const provenance = Array.isArray(asset?.provenance)
    ? (asset.provenance as Array<{ key?: string; value?: unknown }>)
    : [];

  return {
    route: typeof raw.route === "string" ? raw.route : typeof asset?.strategy === "string" ? asset.strategy : undefined,
    issues,
    ssim: typeof metrics?.ssim === "number" ? metrics.ssim : typeof report?.ssim === "number" ? report.ssim : undefined,
    iou: typeof metrics?.iou === "number" ? metrics.iou : typeof report?.iou === "number" ? report.iou : undefined,
    deltaE:
      typeof metrics?.delta_e === "number"
        ? metrics.delta_e
        : typeof report?.delta_e === "number"
          ? report.delta_e
          : undefined,
    topologyOk:
      typeof metrics?.topology_ok === "boolean"
        ? metrics.topology_ok
        : typeof report?.topology_ok === "boolean"
          ? report.topology_ok
          : undefined,
    provenance,
  };
}

function simpleExplanation(region: JobRegionView, parsed: ParsedOutcome): string {
  if (region.status === "approved") {
    return "Logo vetorizado e aprovado nos critérios de qualidade.";
  }
  const firstCode = parsed.issues[0]?.code;
  if (region.status === "needs_review" || firstCode === "DETECTION_AMBIGUOUS") {
    return "Precisa de revisão: o fundo não pôde ser separado com segurança. Tente 'Manter fundo' ou ajuste o recorte.";
  }
  if (firstCode === "QUALITY_GATE_FAILED" && typeof parsed.ssim === "number") {
    const pct = Math.round(parsed.ssim * 100);
    return `Não aprovado: o vetor ficou ${pct}% parecido com o original; exigimos 95%.`;
  }
  return parsed.issues[0]?.message || "Não foi possível aprovar esta região automaticamente.";
}

export function ResultsPanel({
  job,
  pages,
  selection,
  isAdvanced,
  surface,
  onSetSurface,
  onBackToEdit,
  onRecoverBackground,
  onExport,
}: {
  job: JobDetailView;
  pages: PageViewV2[];
  selection?: SelectionV2;
  isAdvanced: boolean;
  surface: "checker" | "light" | "dark";
  onSetSurface: (surface: "checker" | "light" | "dark") => void;
  onBackToEdit: (regionId?: string) => void;
  onRecoverBackground: (regionId: string, background: Background) => void;
  onExport: (target: ExportTarget) => void;
}) {
  const [compareId, setCompareId] = useState<string | null>(null);
  const approvedCount = job.regions.filter((r) => r.status === "approved").length;

  return (
    <section className="ui-section" aria-label="Resultados">
      <div className="ui-section-head">
        <div>
          <h2 className="title-3">Resultados do processamento</h2>
          <p className="caption-2 tabular-nums" role="status">
            {approvedCount} de {job.total} regiões aprovadas
          </p>
        </div>
        <div className="ui-actions">
          <Button type="button" variant="outlined" onClick={() => onBackToEdit()}>
            <ArrowLeftIcon size={16} aria-hidden="true" />
            Voltar aos ajustes
          </Button>
          {approvedCount > 1 ? (
            <Button
              type="button"
              variant="contained"
              onClick={() => onExport({ kind: "job", id: job.id, name: "lote-logos" })}
            >
              <PrinterIcon size={16} aria-hidden="true" />
              Exportar lote (PDF)
            </Button>
          ) : null}
        </div>
      </div>

      <div>
        {job.regions.map((region, index) => {
          const parsed = parseOutcome(region.outcome);
          const assetId = region.asset_id;
          const previewUrl = assetId ? `${apiBaseUrl()}/v2/assets/${assetId}/preview` : undefined;
          const svgUrl = assetId ? `${apiBaseUrl()}/v2/assets/${assetId}/svg` : undefined;
          const isApproved = region.status === "approved" && Boolean(assetId);
          const isComparing = compareId === region.region_id;
          const regionLabel = `Logo ${index + 1}`;
          const selRegion = selection?.regions.find((r) => r.id === region.region_id);
          const regionPage = selRegion ? pages.find((p) => p.index === selRegion.page_index) : undefined;
          const openExport = () => {
            if (!assetId) return;
            onExport({ kind: "asset", id: assetId, name: `logo-${index + 1}`, svgUrl, previewUrl });
          };

          return (
            <article key={region.region_id} className="result-row">
              <div className="result-figure">
                {isApproved && previewUrl ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={previewUrl} alt={`Vetor de ${regionLabel}`} />
                ) : selRegion && regionPage ? (
                  <RegionCrop page={regionPage} region={selRegion} alt={`Recorte original de ${regionLabel}`} />
                ) : (
                  <span className="caption-5">Sem prévia</span>
                )}
              </div>

              <div className="result-body">
                <div className="result-copy">
                  <div className="result-title">
                    <h3 className="title-3">{regionLabel}</h3>
                    <StatusBadge
                      status={
                        region.status === "approved"
                          ? "approved"
                          : region.status === "needs_review"
                            ? "review"
                            : "failed"
                      }
                    />
                    {selRegion ? <span className="caption-5">Página {selRegion.page_index + 1}</span> : null}
                  </div>
                  <p className="caption-2">{simpleExplanation(region, parsed)}</p>
                </div>

                {isApproved && svgUrl ? (
                  <div className="ui-actions">
                    <Button
                      type="button"
                      variant={approvedCount > 1 ? "outlined" : "contained"}
                      onClick={() => void downloadFromUrl(svgUrl, `logo-${index + 1}.svg`)}
                    >
                      <DownloadSimpleIcon size={16} aria-hidden="true" />
                      Baixar SVG
                    </Button>
                    <Button type="button" variant="outlined" onClick={openExport}>
                      Baixar PNG
                    </Button>
                    <Button type="button" variant="outlined" onClick={openExport}>
                      <PrinterIcon size={16} aria-hidden="true" />
                      Para impressão…
                    </Button>
                    <Button
                      type="button"
                      variant="text"
                      aria-expanded={isComparing}
                      onClick={() => setCompareId(isComparing ? null : region.region_id)}
                    >
                      <EyeIcon size={16} aria-hidden="true" />
                      {isComparing ? "Ocultar prévia" : "Comparar"}
                    </Button>
                  </div>
                ) : null}

                {!isApproved ? (
                  <div className="ui-actions">
                    <Button type="button" variant="outlined" onClick={() => onBackToEdit(region.region_id)}>
                      Voltar aos ajustes
                    </Button>
                    <Button
                      type="button"
                      variant="outlined"
                      onClick={() => onRecoverBackground(region.region_id, "transparent")}
                    >
                      Solicitar transparência
                    </Button>
                    <Button
                      type="button"
                      variant="outlined"
                      onClick={() => onRecoverBackground(region.region_id, "preserve")}
                    >
                      Manter fundo
                    </Button>
                  </div>
                ) : null}

                {isAdvanced ? (
                  <div className="result-metrics caption-5 tabular-nums">
                    <span>Estratégia: {routeText(parsed.route)}</span>
                    {typeof parsed.ssim === "number" ? <span>SSIM: {(parsed.ssim * 100).toFixed(1)}%</span> : null}
                    {typeof parsed.iou === "number" ? <span>IoU: {(parsed.iou * 100).toFixed(1)}%</span> : null}
                    {typeof parsed.deltaE === "number" ? <span>Delta E: {parsed.deltaE.toFixed(2)}</span> : null}
                    {typeof parsed.topologyOk === "boolean" ? (
                      <span>Topologia: {parsed.topologyOk ? "OK" : "Divergente"}</span>
                    ) : null}
                    {parsed.provenance.length > 0 ? (
                      <span>
                        Proveniência:{" "}
                        {parsed.provenance
                          .slice(0, 4)
                          .map((p) => `${p.key}=${String(p.value)}`)
                          .join(", ")}
                      </span>
                    ) : null}
                  </div>
                ) : null}
              </div>

              {isComparing && previewUrl ? (
                <div className="result-compare">
                  <div className="ui-section-head">
                    <span className="caption-2">Fundo da prévia</span>
                    <SurfaceSwitch value={surface} onChange={onSetSurface} />
                  </div>
                  <div className="ui-logo-preview" data-surface={surface}>
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={previewUrl} alt={`Prévia de ${regionLabel}`} />
                  </div>
                </div>
              ) : null}
            </article>
          );
        })}
      </div>
    </section>
  );
}
