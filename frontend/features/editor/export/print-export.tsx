import Select from "@mui/material/Select";
import Button from "@mui/material/Button";
import OutlinedInput from "@mui/material/OutlinedInput";
import { useId, useState } from "react";
import type { RefObject } from "react";
import type { PrintLayout } from "../../../lib/api";

function millimeters(value: string) {
  const scaled = Number(value) * 10;
  const rounded = Math.round(scaled);
  return Math.abs(scaled - rounded) <= 1e-8 ? rounded : NaN;
}

const centimeters = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });

export function PrintExport({ headingRef, svg, frameClipped, busy, download }: {
  headingRef: RefObject<HTMLHeadingElement | null>;
  svg: string | null;
  frameClipped: boolean;
  busy: boolean;
  download: (layout: PrintLayout, reportError: (message: string) => void) => Promise<void>;
}) {
  const hint = useId();
  const [paper, setPaper] = useState("a2");
  const [width, setWidth] = useState("40");
  const [height, setHeight] = useState("60");
  const [margin, setMargin] = useState("0");
  const [dpi, setDpi] = useState<150 | 300>(300);
  const [pending, setPending] = useState<PrintLayout["format"] | null>(null);
  const [error, setError] = useState("");
  const custom = paper === "custom";
  const landscape = paper === "a2-landscape";
  const widthMm = custom ? millimeters(width) : landscape ? 594 : 420;
  const heightMm = custom ? millimeters(height) : landscape ? 420 : 594;
  const marginMm = millimeters(margin);
  const widthValid = widthMm >= 10 && widthMm <= 2000;
  const heightValid = heightMm >= 10 && heightMm <= 2000;
  const marginValid = marginMm >= 0 && marginMm * 2 < Math.min(widthMm, heightMm);
  const valid = widthValid && heightValid && marginValid;
  const rasterWidth = Math.round(widthMm * dpi / 25.4);
  const rasterHeight = Math.round(heightMm * dpi / 25.4);
  const canRenderRaster = Math.max(rasterWidth, rasterHeight) <= 8192 && rasterWidth * rasterHeight <= 40_000_000;
  const pageRatio = widthMm / heightMm;

  async function exportFile(format: PrintLayout["format"]) {
    setError("");
    setPending(format);
    try {
      await download({ width_mm: widthMm, height_mm: heightMm, margin_mm: marginMm, format, dpi }, setError);
    } finally {
      setPending(null);
    }
  }

  return <section className="print-export" aria-label="Exportação para impressão">
    <h3 ref={headingRef} tabIndex={-1} className="title-4">Tamanho para impressão</h3>
    <p className="caption-2">Escolha A2 ou use Personalizado para informar largura e altura em cm. O logo é centralizado e mantém a proporção.</p>
    {frameClipped && <p className="caption-2">Recorte pela moldura aplicado. Os cantos externos ficam transparentes.</p>}
    <div className="print-fields">
      <label className="caption-4">Tamanho da página
        <Select native value={paper} disabled={busy} onChange={(event) => setPaper(event.target.value)}>
          <option value="a2">A2 retrato · 42 × 59,4 cm</option>
          <option value="a2-landscape">A2 paisagem · 59,4 × 42 cm</option>
          <option value="custom">Personalizado</option>
        </Select>
      </label>
      {custom && <>
        <label className="caption-4 print-number">Largura em cm
          <OutlinedInput type="number" value={width} disabled={busy} error={!widthValid}
            inputProps={{ min: 1, max: 200, step: 0.1, "aria-describedby": hint }}
            onChange={(event) => setWidth(event.target.value)} />
        </label>
        <label className="caption-4 print-number">Altura em cm
          <OutlinedInput type="number" value={height} disabled={busy} error={!heightValid}
            inputProps={{ min: 1, max: 200, step: 0.1, "aria-describedby": hint }}
            onChange={(event) => setHeight(event.target.value)} />
        </label>
      </>}
      <label className="caption-4 print-number">Margem em cm
        <OutlinedInput type="number" value={margin} disabled={busy} error={widthValid && heightValid && !marginValid}
          inputProps={{ min: 0, step: 0.1, "aria-describedby": hint }}
          onChange={(event) => setMargin(event.target.value)} />
      </label>
    </div>
    {valid && <figure className="print-preview" aria-label="Prévia da página para impressão">
      <div className="print-sheet" style={{ aspectRatio: pageRatio, width: Math.min(160, 104 * pageRatio) }}>
        <div className="print-sheet-content" data-margin={marginMm > 0} style={{
          inset: `${100 * marginMm / heightMm}% ${100 * marginMm / widthMm}%`,
        }}>
          {svg && <img src={svg} alt="" />}
        </div>
      </div>
      <figcaption className="caption-2">
        <strong>{centimeters.format(widthMm / 10)} × {centimeters.format(heightMm / 10)} cm</strong>
        <span>{marginMm ? `Margem de ${centimeters.format(marginMm / 10)} cm em cada lado` : "Sem margem"}</span>
      </figcaption>
    </figure>}
    <div className="print-fields">
      <label className="caption-4">Resolução da imagem
        <Select native value={String(dpi)} disabled={busy} onChange={(event) => setDpi(event.target.value === "150" ? 150 : 300)}>
          <option value="300">300 DPI · mais detalhe</option>
          <option value="150">150 DPI · arquivo menor</option>
        </Select>
      </label>
    </div>
    <p id={hint} className="caption-2" aria-live="polite">
      {!widthValid || !heightValid ? "Use medidas de 1 a 200 cm, com até uma casa decimal."
        : !marginValid ? "Use uma margem em centímetros que deixe espaço para o logo."
        : !canRenderRaster ? "A imagem excede o limite. Escolha 150 DPI, reduza a página ou baixe em SVG ou PDF."
        : `${rasterWidth} × ${rasterHeight} px para PNG, TIFF e WebP.`}
    </p>
    <div className="button-group">
      <Button type="button" variant="contained" disabled={busy || !valid} onClick={() => void exportFile("pdf")}>Baixar PDF vetorial</Button>
      <Button type="button" variant="outlined" disabled={busy || !valid} onClick={() => void exportFile("svg")}>Baixar SVG com tamanho</Button>
      <Button type="button" variant="outlined" disabled={busy || !valid || !canRenderRaster} onClick={() => void exportFile("png")}>Baixar PNG para impressão</Button>
      <Button type="button" variant="outlined" disabled={busy || !valid || !canRenderRaster} onClick={() => void exportFile("tiff")}>Baixar TIFF</Button>
      <Button type="button" variant="outlined" disabled={busy || !valid || !canRenderRaster} onClick={() => void exportFile("webp")}>Baixar WebP</Button>
    </div>
    {pending && <p className="caption-2" role="status">Preparando {pending === "webp" ? "WebP…" : `${pending.toUpperCase()} para impressão…`}</p>}
    {error && <p className="caption-2 print-error" role="alert">{error}</p>}
  </section>;
}
