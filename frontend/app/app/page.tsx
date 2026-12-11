"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import Paper from "@mui/material/Paper";
import { SparkleIcon } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { appCopy } from "../../content/app.pt-BR";
import { V2ApiError } from "../../lib/api/client";
import { useProjects, useUploadDocument, useUsage } from "../../lib/api/hooks";
import { EmptyState, FileDropzone, PageHeader, ProjectCard, UsageMeter, useToast } from "../../ui";

async function createSampleLogoFile(): Promise<File> {
  const canvas = document.createElement("canvas");
  canvas.width = 480;
  canvas.height = 200;
  const ctx = canvas.getContext("2d");
  if (ctx) {
    ctx.fillStyle = "#14213d";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "#fca311";
    ctx.fillRect(48, 44, 112, 112);
    ctx.fillStyle = "#e5e5e5";
    ctx.beginPath();
    ctx.arc(340, 100, 56, 0, Math.PI * 2);
    ctx.fill();
  }
  const blob = await new Promise<Blob>((resolve, reject) => {
    canvas.toBlob((result) => {
      if (result) resolve(result);
      else reject(new Error("Não foi possível gerar o arquivo de exemplo."));
    }, "image/png");
  });
  return new File([blob], "exemplo-logos.png", { type: "image/png" });
}

export default function AppHomePage() {
  const router = useRouter();
  const { showToast } = useToast();
  const projects = useProjects({ limit: 6 });
  const usage = useUsage();
  const uploadDocument = useUploadDocument();
  const [uploadError, setUploadError] = useState("");

  async function handleFile(file: File) {
    setUploadError("");
    try {
      const doc = await uploadDocument.mutateAsync({ file });
      router.push(`/app/editor?doc=${encodeURIComponent(doc.id)}`);
    } catch (cause) {
      const message = cause instanceof V2ApiError ? cause.message : "Não foi possível enviar o arquivo.";
      setUploadError(message);
      showToast({ message, severity: "error" });
    }
  }

  async function handleSampleFile() {
    setUploadError("");
    try {
      const sample = await createSampleLogoFile();
      await handleFile(sample);
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : "Não foi possível criar o arquivo de exemplo.";
      setUploadError(message);
    }
  }

  const recentItems = projects.data?.items ?? [];
  const storageUsedMiB = Math.round(((usage.data?.storage_bytes_used ?? 0) / (1024 * 1024)) * 10) / 10;
  const storageLimitMiB = Math.max(1, Math.round((usage.data?.storage_bytes_limit ?? 200 * 1024 * 1024) / (1024 * 1024)));

  return (
    <div style={{ display: "grid", gap: "1.5rem" }}>
      <PageHeader title={appCopy.home.title} description={appCopy.home.subtitle} />

      <FileDropzone
        title={appCopy.home.dropzoneTitle}
        subtitle={appCopy.home.dropzoneSubtitle}
        buttonLabel={uploadDocument.isPending ? "Enviando arquivo…" : appCopy.home.dropzoneButton}
        busy={uploadDocument.isPending}
        maxBytes={usage.data?.max_file_bytes}
        onSelectFile={(file) => void handleFile(file)}
      />

      {uploadError ? <Alert severity="error">{uploadError}</Alert> : null}

      <Paper sx={{ p: 5, display: "grid", gap: 4 }}>
        <h2 className="title-3">{appCopy.home.usageTitle}</h2>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 16rem), 1fr))",
            gap: "1rem",
          }}
        >
          <UsageMeter
            label={appCopy.home.usageRegionsLabel}
            used={usage.data?.regions_used ?? 0}
            limit={usage.data?.regions_limit ?? 50}
          />
          <UsageMeter
            label={appCopy.home.usageStorageLabel}
            used={storageUsedMiB}
            limit={storageLimitMiB}
            unit="MiB"
          />
        </div>
      </Paper>

      <section aria-labelledby="recent-projects-heading" style={{ display: "grid", gap: "1rem" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "1rem" }}>
          <h2 id="recent-projects-heading" className="title-3">
            {appCopy.home.recentProjectsTitle}
          </h2>
          <Button component={Link} href="/app/projetos" size="small">
            {appCopy.home.viewAllProjects}
          </Button>
        </div>

        {projects.isPending ? (
          <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }} role="status">
            <CircularProgress size={18} />
            <span className="body-3">Carregando projetos…</span>
          </div>
        ) : recentItems.length > 0 ? (
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 17rem), 1fr))",
              gap: "1rem",
            }}
          >
            {recentItems.slice(0, 6).map((project) => (
              <ProjectCard
                key={project.id}
                id={project.id}
                name={project.name}
                documentCount={project.document_count}
                assetCount={project.asset_count}
                updatedAt={project.updated_at}
                thumbnailUrl={project.thumbnail_url}
              />
            ))}
          </div>
        ) : (
          <EmptyState
            icon={<SparkleIcon size={26} weight="duotone" />}
            title={appCopy.home.firstUse.title}
            description={appCopy.home.firstUse.description}
            steps={appCopy.home.firstUse.steps}
            secondaryAction={
              <Button
                type="button"
                variant="outlined"
                disabled={uploadDocument.isPending}
                onClick={() => void handleSampleFile()}
              >
                {appCopy.home.firstUse.sampleAction}
              </Button>
            }
          />
        )}
      </section>
    </div>
  );
}
