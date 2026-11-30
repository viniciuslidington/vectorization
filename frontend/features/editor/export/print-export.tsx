import Select from "@mui/material/Select";
import Button from "@mui/material/Button";
import OutlinedInput from "@mui/material/OutlinedInput";
import { useId, useState } from "react";
import type { RefObject } from "react";
import type { PrintLayout } from "../../../lib/api";
import { PrintPageSizeFields } from "./print-page-size-fields";
import { centimeters, defaultPaper, isPrintDimension, millimeters, pageDimensions, readPrintSize, savePrintSize, sizeLabel } from "./print-size";
const resolutions = [150, 300, 600] as const;

export function PrintExport({ headingRef, svg, frameClipped, busy, outlineBlocked, download }: {
  headingRef: RefObject<HTMLHeadingElement | null>;
  svg: string | null;
  frameClipped: boolean;
  busy: boolean;
  outlineBlocked: boolean;
  download: (layout: PrintLayout, reportError: (message: string) => void) => Promise<void>;
}) {
  const hint = useId();
  const [savedSize, setSavedSize] = useState(readPrintSize);
  const [size, setSize] = useState({
    paper: savedSize?.paper ?? defaultPaper,
    width: savedSize?.paper === "custom" ? String(savedSize.widthMm / 10) : "40",
    height: savedSize?.paper === "custom" ? String(savedSize.heightMm / 10) : "60",
  });
  const [saveError, setSaveError] = useState("");
  const [margin, setMargin] = useState("0");
  const [dpi, setDpi] = useState<PrintLayout["dpi"]>(300);
  const [pending, setPending] = useState<PrintLayout["format"] | null>(null);
  const [error, setError] = useState("");
  const { paper } = size;
  const { widthMm, heightMm } = pageDimensions(size);
  const marginMm = millimeters(margin);
  const widthValid = isPrintDimension(widthMm);
  const heightValid = isPrintDimension(heightMm);
  const sizeSaved = savedSize?.paper === paper && savedSize.widthMm === widthMm && savedSize.heightMm === heightMm;
  const marginValid = marginMm >= 0 && marginMm * 2 < Math.min(widthMm, heightMm);
  const valid = widthValid && heightValid && marginValid;
  const canDownload = valid && !busy && !outlineBlocked;
  const pngWidth = Math.round(widthMm * dpi / 25.4);
  const pngHeight = Math.round(heightMm * dpi / 25.4);
  const maxSide = dpi === 600 ? 16_384 : 8192;
  const maxPixels = dpi === 600 ? 144_000_000 : 40_000_000;
  const canRenderPng = Math.max(pngWidth, pngHeight) <= maxSide && pngWidth * pngHeight <= maxPixels;
  const pageRatio = widthMm / heightMm;

  function savePreferredSize() {
    const preference = { paper, widthMm, heightMm };
    try {
      savePrintSize(preference);
      setSavedSize(preference);
      setSaveError("");
    } catch {
      setSaveError("Não foi possível salvar o tamanho neste navegador.");
    }
  }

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
    <p className="caption-2">Escolha um formato de papel ou informe as medidas em centímetros. O logo mantém a proporção.</p>
    {frameClipped && <p className="caption-2">Recorte pela moldura aplicado. Os cantos externos ficam transparentes.</p>}
    <div className="print-fields">
      <PrintPageSizeFields size={size} label="Tamanho da página" busy={busy} hint={hint} change={setSize} />
      <label className="caption-4 print-number">Margem em cm
        <OutlinedInput type="number" value={margin} disabled={busy} error={widthValid && heightValid && !marginValid}
          inputProps={{ min: 0, step: 0.1, "aria-describedby": hint }}
          onChange={(event) => setMargin(event.target.value)} />
      </label>
    </div>
    <div className="button-group">
      <Button type="button" variant="outlined" disabled={busy || !widthValid || !heightValid || sizeSaved}
        onClick={savePreferredSize}>Salvar como padrão</Button>
      <span className="caption-2" aria-live="polite">
        {savedSize && `Padrão salvo neste navegador · ${sizeLabel(savedSize.widthMm, savedSize.heightMm)}`}
      </span>
    </div>
    {saveError && <p className="caption-2 print-error" role="alert">{saveError}</p>}
    {valid && <figure className="print-preview" aria-label="Prévia da página para impressão">
      <div className="print-sheet" style={{ aspectRatio: pageRatio, width: Math.min(160, 104 * pageRatio) }}>
        <div className="print-sheet-content" data-margin={marginMm > 0} style={{
          inset: `${100 * marginMm / heightMm}% ${100 * marginMm / widthMm}%`,
        }}>
          {svg && <img src={svg} alt="" />}
        </div>
      </div>
      <figcaption className="caption-2">
        <strong>{sizeLabel(widthMm, heightMm)}</strong>
        <span>{marginMm ? `Margem de ${centimeters.format(marginMm / 10)} cm em cada lado` : "Sem margem"}</span>
      </figcaption>
    </figure>}
    <div className="print-fields">
      <label className="caption-4">Resolução do PNG
        <Select native value={String(dpi)} disabled={busy} onChange={(event) => {
          const selected = resolutions.find((value) => String(value) === event.target.value);
          if (selected !== undefined) setDpi(selected);
        }}>
          <option value="600">600 DPI · máxima resolução</option>
          <option value="300">300 DPI · impressão padrão</option>
          <option value="150">150 DPI · arquivo menor</option>
        </Select>
      </label>
    </div>
    <p id={hint} className="caption-2" aria-live="polite">
      {!widthValid || !heightValid ? "Use medidas de 1 a 200 cm, com até uma casa decimal."
        : !marginValid ? "Use uma margem em centímetros que deixe espaço para o logo."
        : !canRenderPng ? "O PNG excede o limite. Reduza o DPI ou a página, ou baixe em SVG ou PDF."
        : `PNG de ${pngWidth} × ${pngHeight} px.${dpi === 600 ? " A exportação pode demorar mais." : ""}`}
    </p>
    <div className="button-group">
      <Button type="button" variant="contained" disabled={!canDownload} onClick={() => void exportFile("pdf")}>Baixar PDF vetorial</Button>
      <Button type="button" variant="outlined" disabled={!canDownload} onClick={() => void exportFile("svg")}>Baixar SVG com tamanho</Button>
      <Button type="button" variant="outlined" disabled={!canDownload || !canRenderPng} onClick={() => void exportFile("png")}>Baixar PNG para impressão</Button>
    </div>
    {pending && <p className="caption-2" role="status">Preparando {pending.toUpperCase()} para impressão…</p>}
    {error && <p className="caption-2 print-error" role="alert">{error}</p>}
  </section>;
}
