"use client";

import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import { SparkleIcon } from "@phosphor-icons/react/ssr";
import { useState } from "react";
import { appCopy } from "../../../../content/app.pt-BR";
import {
  ConfirmDialog,
  Disclosure,
  EmptyState,
  FileDropzone,
  KeyboardHint,
  LogoTile,
  PageHeader,
  ProjectCard,
  StatusBadge,
  UsageMeter,
  useToast,
} from "../../../../ui";

const SAMPLE_SVG_URI =
  "data:image/svg+xml;utf8," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 80"><rect x="14" y="14" width="36" height="52" rx="10" fill="#5638b4"/><circle cx="78" cy="40" r="22" fill="#e67e22"/></svg>',
  );

export default function DevUiShowcasePage() {
  const { showToast } = useToast();
  const [confirmOpen, setConfirmOpen] = useState(false);

  return (
    <div style={{ display: "grid", gap: "1.5rem" }}>
      <PageHeader
        title={appCopy.devUi.title}
        description={appCopy.devUi.subtitle}
        breadcrumbs={[{ label: "Início", href: "/app" }, { label: "Catálogo de UI" }]}
        actions={
          <Button
            type="button"
            variant="contained"
            onClick={() =>
              showToast({
                message: "Projeto movido para a lixeira.",
                severity: "success",
                actionLabel: "Desfazer",
                onAction: () => {},
              })
            }
          >
            Testar Toast
          </Button>
        }
      />

      <Paper sx={{ p: 5, display: "grid", gap: 4 }}>
        <h2 className="title-3">Tokens de status e atalhos</h2>
        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem" }}>
          <StatusBadge status="approved" />
          <StatusBadge status="review" />
          <StatusBadge status="processing" />
          <StatusBadge status="failed" />
          <StatusBadge status="ready" />
          <StatusBadge status="archived" />
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: "1rem" }}>
          <KeyboardHint keys={["Ctrl", "Z"]} label="Desfazer" />
          <KeyboardHint keys={["?"]} label="Atalhos" />
        </div>
      </Paper>

      <Paper sx={{ p: 5, display: "grid", gap: 4 }}>
        <h2 className="title-3">Medidor de uso e divulgação progressiva</h2>
        <div style={{ display: "grid", gap: "1rem", maxWidth: "28rem" }}>
          <UsageMeter label="Regiões processadas" used={18} limit={50} />
          <UsageMeter label="Cota próxima do limite" used={42} limit={50} hint="Renova em 1º de janeiro" />
          <UsageMeter label="Limite atingido" used={50} limit={50} />
        </div>
        <Disclosure label="Modo avançado (DPI e métricas)">
          <p className="caption-2">Controles de DPI, contorno em mm e métricas SSIM/IoU aparecem aqui.</p>
        </Disclosure>
      </Paper>

      <div className="ui-card-grid">
        <ProjectCard
          id="exemplo-1"
          name="Manual de Marca Norte"
          documentCount={2}
          assetCount={6}
          updatedAt="2026-12-10T10:00:00.000Z"
          onRename={() => showToast({ message: "Renomear projeto", severity: "info" })}
          onDelete={() => setConfirmOpen(true)}
        />
        <LogoTile
          name="Norte — principal.svg"
          subtitle="Vetor nativo"
          previewUrl={SAMPLE_SVG_URI}
          status="approved"
          onExport={() => showToast({ message: "Abrindo opções de exportação", severity: "info" })}
        />
        <LogoTile
          name="Órbita — revisão.svg"
          subtitle="Traçado raster"
          previewUrl={SAMPLE_SVG_URI}
          status="review"
          defaultSurface="dark"
        />
      </div>

      <FileDropzone onSelectFile={(file) => showToast({ message: `Selecionado: ${file.name}`, severity: "info" })} />

      <EmptyState
        icon={<SparkleIcon size={24} weight="duotone" />}
        title="Estado vazio de exemplo"
        description="Orientação em linguagem simples para o primeiro uso."
        steps={["1. Envie o PDF.", "2. Revise os recortes.", "3. Exporte em SVG ou PDF."]}
      />

      <ConfirmDialog
        open={confirmOpen}
        title="Excluir projeto de exemplo?"
        description="Você poderá desfazer esta ação por 24 horas."
        confirmLabel="Excluir"
        destructive
        onCancel={() => setConfirmOpen(false)}
        onConfirm={() => {
          setConfirmOpen(false);
          showToast({ message: "Ação confirmada.", severity: "warning" });
        }}
      />
    </div>
  );
}
