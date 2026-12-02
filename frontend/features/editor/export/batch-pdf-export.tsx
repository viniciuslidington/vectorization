import Button from "@mui/material/Button";
import { DownloadSimpleIcon } from "@phosphor-icons/react/ssr";
import { useId, useState } from "react";
import { PrintPageSizeFields } from "./print-page-size-fields";
import { isPrintDimension, pageDimensions } from "./print-size";

export function BatchPdfExport({ url, busy, download }: {
  url: string;
  busy: boolean;
  download: (path: string, filename: string) => void;
}) {
  const hint = useId();
  const [size, setSize] = useState({ paper: "a4", width: "21", height: "29.7" });
  const { widthMm, heightMm } = pageDimensions(size);
  const valid = isPrintDimension(widthMm) && isPrintDimension(heightMm);

  return <form className="print-export" aria-label="Exportação em lote" onSubmit={(event) => {
    event.preventDefault();
    if (!valid || busy) return;
    const query = new URLSearchParams({ width_mm: String(widthMm), height_mm: String(heightMm) });
    download(`${url}?${query}`, "logomarcas.pdf");
  }}>
    <h3 className="title-3">PDF em lote</h3>
    <div className="print-fields">
      <PrintPageSizeFields size={size} label="Tamanho do PDF em lote" busy={busy} hint={hint} change={setSize} />
    </div>
    <p id={hint} className="caption-2" aria-live="polite">
      {valid ? "Uma logomarca por página, com o mesmo tamanho em todo o PDF."
        : "Use medidas de 1 a 200 cm, com até uma casa decimal."}
    </p>
    <div className="button-group">
      <Button type="submit" variant="contained" disabled={!valid || busy}>
        <DownloadSimpleIcon aria-hidden="true" size={16} /> Baixar tudo em PDF
      </Button>
    </div>
  </form>;
}
