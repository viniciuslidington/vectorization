import Select from "@mui/material/Select";
import Paper from "@mui/material/Paper";
import type { RefObject } from "react";
import type { Box, PageView, PrintLayout, Region } from "../../../lib/api";
import type { ImageSize } from "../export/download";
import { PrintExport } from "../export/print-export";
import { ScreenPngExport } from "../export/screen-png-export";
import { PreviewLoading } from "./preview-loading";

export function AssetComparison({ headingRef, printHeadingRef, region, page, source, sourceError, svg, error, surface, setSurface, exportBox, frameClipped, downloadPng, downloadPrint, busy }: {
  headingRef: RefObject<HTMLHeadingElement | null>; printHeadingRef: RefObject<HTMLHeadingElement | null>;
  region: Region; page: PageView; source: string | null; sourceError: string | null; svg: string | null; error: string | null;
  surface: string; setSurface: (value: string) => void;
  exportBox?: Box; frameClipped: boolean; downloadPng: (size: ImageSize) => void; busy: boolean;
  downloadPrint: (layout: PrintLayout, reportError: (message: string) => void) => Promise<void>;
}) {
  const [left, top, right, bottom] = region.bbox;
  const width = right - left;
  const height = bottom - top;
  const ratio = (page.width * width) / (page.height * height);
  const frame = { aspectRatio: ratio, width: `min(100%, ${24 * ratio}rem)` };
  const exportRatio = exportBox ? (exportBox[2] - exportBox[0]) / (exportBox[3] - exportBox[1]) : 0;
  return <Paper component="section" className="panel results-panel" aria-label="Comparação do SVG aprovado">
    <div className="panel-head"><h2 className="title-3" ref={headingRef} tabIndex={-1}>Comparação visual</h2>
      <label className="inline-control caption-4">Fundo da prévia <Select native value={surface} onChange={(event) => setSurface(event.target.value)}>
        <option value="checker">Quadriculado</option><option value="light">Claro</option><option value="dark">Escuro</option>
      </Select></label></div>
    <div className="comparison-content">
      <div className="compare-grid">
        <figure>
          <figcaption className="caption-1">Região original</figcaption>
          <div className="asset-frame crop" data-surface={surface} style={frame}>
            {source ? <img alt="Região original do documento" src={source} style={{
              width: `${100 / width}%`, height: `${100 / height}%`,
              left: `${-left * 100 / width}%`, top: `${-top * 100 / height}%`,
            }} /> : sourceError ? <p role="alert" className="caption-2">{sourceError}</p>
              : <PreviewLoading>Carregando região…</PreviewLoading>}
          </div>
        </figure>
        <figure>
          <figcaption className="caption-1">SVG aprovado</figcaption>
          <div className="asset-frame" data-surface={surface} style={frame}>
            {svg ? <img alt="SVG aprovado" src={svg} /> : error ? <p role="alert" className="caption-2">{error}</p>
              : <PreviewLoading>Carregando SVG…</PreviewLoading>}
          </div>
        </figure>
      </div>
      {exportBox && <div key={region.id} className="comparison-exports">
        <PrintExport headingRef={printHeadingRef} svg={svg} frameClipped={frameClipped} busy={busy} download={downloadPrint} />
        {svg && Number.isFinite(exportRatio) && exportRatio > 0 && <details className="screen-export">
          <summary className="caption-1">PNG em pixels</summary>
          <ScreenPngExport ratio={exportRatio} busy={busy} download={downloadPng} />
        </details>}
      </div>}
    </div>
  </Paper>;
}
