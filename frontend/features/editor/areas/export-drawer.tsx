"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import Divider from "@mui/material/Divider";
import Drawer from "@mui/material/Drawer";
import IconButton from "@mui/material/IconButton";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { DownloadSimpleIcon, PrinterIcon, XIcon } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { V2ApiError } from "../../../lib/api/client";
import { useExport, useExportStatus, useUsage } from "../../../lib/api/hooks";
import type { ExportFormat, OutlineStyle, PrintDpi } from "../../../lib/api/types";
import { useToast } from "../../../ui";
import { downloadFromUrl } from "../export/download-url";
import {
  defaultPaper,
  isPrintDimension,
  pageDimensions,
  paperSizes,
  readPrintSize,
  savePrintSize,
  sizeLabel,
} from "../export/print-size";

export type ExportTarget = {
  kind: "asset" | "job";
  id: string;
  name: string;
  svgUrl?: string;
  previewUrl?: string;
};

const SIMPLE_PRESETS = [
  { id: "a4", name: "A4 (21 × 29,7 cm)", widthMm: 210, heightMm: 297 },
  { id: "a3", name: "A3 (29,7 × 42 cm)", widthMm: 297, heightMm: 420 },
  { id: "a2", name: "A2 (42 × 59,4 cm)", widthMm: 420, heightMm: 594 },
  { id: "cartao", name: "Cartão de visita (9 × 5 cm)", widthMm: 90, heightMm: 50 },
] as const;

function triggerDownloadUrl(url: string, filename?: string) {
  void downloadFromUrl(url, filename);
}

export function ExportDrawer({
  open,
  target,
  isAdvanced = false,
  onClose,
}: {
  open: boolean;
  target: ExportTarget | null;
  isAdvanced?: boolean;
  onClose: () => void;
}) {
  const { showToast } = useToast();
  const usage = useUsage({ enabled: open });
  const exportMutation = useExport();

  const [activeExportId, setActiveExportId] = useState<string | null>(null);
  const exportStatus = useExportStatus(activeExportId, { enabled: open && Boolean(activeExportId) });
  const downloadedIdRef = useRef<string | null>(null);

  const [preset, setPreset] = useState<string>(defaultPaper);
  const [customWidth, setCustomWidth] = useState("420");
  const [customHeight, setCustomHeight] = useState("594");
  const [marginMm, setMarginMm] = useState("10");
  const [dpi, setDpi] = useState<PrintDpi>(300);
  const [outline, setOutline] = useState<OutlineStyle>("none");
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState("");

  useEffect(() => {
    const saved = readPrintSize();
    if (saved) {
      setPreset(saved.paper);
      setCustomWidth(String(saved.widthMm));
      setCustomHeight(String(saved.heightMm));
    }
  }, []);

  useEffect(() => {
    if (!open) {
      setActiveExportId(null);
      downloadedIdRef.current = null;
      setErrorCode(null);
      setErrorMessage("");
    }
  }, [open]);

  useEffect(() => {
    const record = exportStatus.data;
    if (!record) return;
    if (record.status === "completed" && record.download_url && downloadedIdRef.current !== record.export_id) {
      downloadedIdRef.current = record.export_id;
      triggerDownloadUrl(record.download_url, record.filename);
      showToast({ message: `Exportação pronta: ${record.filename}`, severity: "success" });
      setActiveExportId(null);
    } else if (record.status === "failed") {
      setErrorCode(record.error_code ?? "EXPORT_FAILED");
      setErrorMessage(record.error_message || "Não foi possível gerar o arquivo de exportação.");
      setActiveExportId(null);
    }
  }, [exportStatus.data, showToast]);

  const maxPrintDpi = usage.data?.max_print_dpi ?? 300;
  const effectiveDpi = dpi > maxPrintDpi ? (maxPrintDpi as PrintDpi) : dpi;

  const dimensions = useMemo(() => {
    if (!isAdvanced) {
      const found = SIMPLE_PRESETS.find((item) => item.id === preset) ?? SIMPLE_PRESETS[2];
      return { widthMm: found.widthMm, heightMm: found.heightMm };
    }
    return pageDimensions({ paper: preset, width: customWidth, height: customHeight });
  }, [customHeight, customWidth, isAdvanced, preset]);

  const marginValue = Number(marginMm);
  const validMargin = Number.isFinite(marginValue) && marginValue >= 0 && marginValue <= 100;
  const validSize =
    isPrintDimension(dimensions.widthMm) &&
    isPrintDimension(dimensions.heightMm) &&
    validMargin &&
    marginValue * 2 < Math.min(dimensions.widthMm, dimensions.heightMm);

  const isGenerating =
    exportMutation.isPending ||
    Boolean(activeExportId && exportStatus.data?.status !== "completed" && exportStatus.data?.status !== "failed");

  async function startExport(format: ExportFormat) {
    if (!target) return;
    setErrorCode(null);
    setErrorMessage("");

    if (target.kind === "asset" && format === "svg" && outline === "none" && target.svgUrl) {
      triggerDownloadUrl(target.svgUrl, `${target.name}.svg`);
      return;
    }

    const widthMm = isPrintDimension(dimensions.widthMm) ? dimensions.widthMm : 420;
    const heightMm = isPrintDimension(dimensions.heightMm) ? dimensions.heightMm : 594;
    const margin = validMargin ? marginValue : 10;

    if (isAdvanced && isPrintDimension(widthMm) && isPrintDimension(heightMm)) {
      savePrintSize({ paper: preset, widthMm, heightMm });
    }

    try {
      const record = await exportMutation.mutateAsync({
        request: {
          asset_id: target.kind === "asset" ? target.id : undefined,
          job_id: target.kind === "job" ? target.id : undefined,
          format,
          layout: {
            width_mm: widthMm,
            height_mm: heightMm,
            margin_mm: margin,
            dpi: format === "png" ? effectiveDpi : undefined,
            outline,
          },
        },
      });

      if (record.status === "completed" && record.download_url) {
        triggerDownloadUrl(record.download_url, record.filename);
        showToast({ message: `Exportação pronta: ${record.filename}`, severity: "success" });
      } else {
        downloadedIdRef.current = null;
        setActiveExportId(record.export_id);
      }
    } catch (cause) {
      if (cause instanceof V2ApiError) {
        setErrorCode(cause.code);
        setErrorMessage(cause.message);
      } else {
        setErrorCode("EXPORT_FAILED");
        setErrorMessage("Não foi possível iniciar a exportação.");
      }
    }
  }

  const previewW = isPrintDimension(dimensions.widthMm) ? dimensions.widthMm : 420;
  const previewH = isPrintDimension(dimensions.heightMm) ? dimensions.heightMm : 594;
  const previewMargin = validMargin ? Math.min(marginValue, Math.min(previewW, previewH) * 0.4) : 10;

  return (
    <Drawer
      anchor="right"
      open={open}
      onClose={onClose}
      slotProps={{
        paper: {
          sx: { width: { xs: "100%", sm: 420 }, p: 4, display: "grid", gap: 3, alignContent: "start" },
        },
      }}
    >
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.75rem" }}>
        <div style={{ minWidth: 0 }}>
          <h2 className="title-3" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            Exportar {target?.name ?? "logo"}
          </h2>
          <p className="caption-2">
            {target?.kind === "job" ? "Lote completo do processamento" : "Reexporte sem reprocessar"}
          </p>
        </div>
        <IconButton aria-label="Fechar painel de exportação" onClick={onClose}>
          <XIcon size={20} aria-hidden="true" />
        </IconButton>
      </div>

      {target?.kind === "asset" ? (
        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem" }}>
          <Button
            type="button"
            variant="contained"
            disabled={isGenerating}
            onClick={() => void startExport("svg")}
          >
            <DownloadSimpleIcon size={16} aria-hidden="true" />
            Baixar SVG
          </Button>
          <Button
            type="button"
            variant="outlined"
            disabled={isGenerating}
            onClick={() => void startExport("png")}
          >
            <DownloadSimpleIcon size={16} aria-hidden="true" />
            Baixar PNG
          </Button>
        </div>
      ) : null}

      <Divider />

      <section aria-label="Exportação para impressão" style={{ display: "grid", gap: "1rem" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.5rem" }}>
          <h3 className="title-4">Para impressão</h3>
          <span className="caption-5 tabular-nums">{sizeLabel(previewW, previewH)}</span>
        </div>

        <div
          style={{
            border: "1px solid var(--mui-palette-divider)",
            borderRadius: "var(--radius-2, 8px)",
            padding: "1rem",
            display: "grid",
            placeItems: "center",
            background: "var(--mui-palette-background-default)",
          }}
        >
          <svg
            viewBox={`0 0 ${previewW} ${previewH}`}
            style={{ maxHeight: 140, maxWidth: "100%", border: "1px solid #cbd5e1", background: "#fff" }}
            role="img"
            aria-label={`Prévia da folha ${previewW} por ${previewH} mm com margem de ${previewMargin} mm`}
          >
            <rect
              x={previewMargin}
              y={previewMargin}
              width={Math.max(1, previewW - previewMargin * 2)}
              height={Math.max(1, previewH - previewMargin * 2)}
              fill="none"
              stroke="#94a3b8"
              strokeDasharray="6 4"
              strokeWidth={Math.max(1, Math.min(previewW, previewH) * 0.006)}
            />
            {target?.previewUrl ? (
              <image
                href={target.previewUrl}
                x={previewMargin}
                y={previewMargin}
                width={Math.max(1, previewW - previewMargin * 2)}
                height={Math.max(1, previewH - previewMargin * 2)}
                preserveAspectRatio="xMidYMid meet"
              />
            ) : null}
          </svg>
        </div>

        {!isAdvanced ? (
          <TextField
            select
            size="small"
            label="Tamanho da folha"
            value={SIMPLE_PRESETS.some((p) => p.id === preset) ? preset : "a2"}
            onChange={(event) => setPreset(event.target.value)}
            fullWidth
          >
            {SIMPLE_PRESETS.map((item) => (
              <MenuItem key={item.id} value={item.id}>
                {item.name}
              </MenuItem>
            ))}
          </TextField>
        ) : (
          <div style={{ display: "grid", gap: "0.75rem" }}>
            <TextField
              select
              size="small"
              label="Tamanho da página"
              value={preset}
              onChange={(event) => setPreset(event.target.value)}
              fullWidth
            >
              {paperSizes.map((item) => (
                <MenuItem key={item.id} value={item.id}>
                  {item.name} ({item.widthMm} × {item.heightMm} mm)
                </MenuItem>
              ))}
              <MenuItem value="custom">Personalizado (mm)</MenuItem>
            </TextField>

            {preset === "custom" ? (
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem" }}>
                <TextField
                  size="small"
                  type="number"
                  label="Largura (mm)"
                  value={customWidth}
                  onChange={(event) => setCustomWidth(event.target.value)}
                  slotProps={{ htmlInput: { min: 10, max: 2000 } }}
                />
                <TextField
                  size="small"
                  type="number"
                  label="Altura (mm)"
                  value={customHeight}
                  onChange={(event) => setCustomHeight(event.target.value)}
                  slotProps={{ htmlInput: { min: 10, max: 2000 } }}
                />
              </div>
            ) : null}

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem" }}>
              <TextField
                size="small"
                type="number"
                label="Margem (mm)"
                value={marginMm}
                onChange={(event) => setMarginMm(event.target.value)}
                slotProps={{ htmlInput: { min: 0, max: 100 } }}
              />
              <TextField
                select
                size="small"
                label="Resolução (DPI)"
                value={effectiveDpi}
                onChange={(event) => setDpi(Number(event.target.value) as PrintDpi)}
              >
                <MenuItem value={150}>150 DPI</MenuItem>
                <MenuItem value={300}>300 DPI</MenuItem>
                <MenuItem value={600} disabled={maxPrintDpi < 600}>
                  600 DPI {maxPrintDpi < 600 ? "(plano superior)" : ""}
                </MenuItem>
              </TextField>
            </div>

            <TextField
              select
              size="small"
              label="Contorno"
              value={outline}
              onChange={(event) => setOutline(event.target.value as OutlineStyle)}
              fullWidth
            >
              <MenuItem value="none">Sem contorno</MenuItem>
              <MenuItem value="white">Contorno branco</MenuItem>
              <MenuItem value="black">Contorno preto</MenuItem>
            </TextField>
          </div>
        )}

        {isGenerating ? (
          <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }} role="status">
            <CircularProgress size={18} />
            <span className="body-3">Gerando…</span>
          </div>
        ) : null}

        {errorMessage ? (
          <Alert
            severity={errorCode === "EMAIL_NOT_VERIFIED" || errorCode === "QUOTA_EXCEEDED" ? "warning" : "error"}
            action={
              errorCode === "EMAIL_NOT_VERIFIED" ? (
                <Button component={Link} href="/app/conta" size="small" color="inherit">
                  Confirme seu email
                </Button>
              ) : undefined
            }
          >
            {errorMessage}
          </Alert>
        ) : null}

        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem" }}>
          <Button
            type="button"
            variant="contained"
            disabled={!validSize || isGenerating}
            onClick={() => void startExport("pdf")}
          >
            <PrinterIcon size={16} aria-hidden="true" />
            Baixar PDF vetorial
          </Button>
          <Button
            type="button"
            variant="outlined"
            disabled={!validSize || isGenerating}
            onClick={() => void startExport("png")}
          >
            Baixar PNG ({effectiveDpi} DPI)
          </Button>
        </div>
      </section>
    </Drawer>
  );
}
