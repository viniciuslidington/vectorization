"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import { FolderOpenIcon } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useRef, useState } from "react";
import { appCopy } from "../../../content/app.pt-BR";
import { ExportDrawer } from "../../../features/editor/areas/export-drawer";
import type { ExportTarget } from "../../../features/editor/areas/export-drawer";
import { resolveApiMediaUrl } from "../../../features/editor/media-url";
import { useEditorMode } from "../../../features/editor/state/preferences";
import { V2ApiError } from "../../../lib/api/client";
import { useProject, useUploadDocument } from "../../../lib/api/hooks";
import type { DocumentStatus, JobStatus } from "../../../lib/api/types";
import { EmptyState, LogoTile, PageHeader, StatusBadge, useToast } from "../../../ui";
import type { ProductStatus } from "../../../ui";

function mapDocStatus(status: DocumentStatus): ProductStatus {
  if (status === "inspecting") return "processing";
  if (status === "ready") return "ready";
  if (status === "archived") return "review";
  return "failed";
}

function mapJobStatus(status: JobStatus): ProductStatus {
  if (status === "queued" || status === "running") return "processing";
  if (status === "completed") return "approved";
  if (status === "partial") return "review";
  return "failed";
}

function ProjetoContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const projectId = searchParams.get("id")?.trim() ?? "";
  const project = useProject(projectId || null, { enabled: Boolean(projectId) });
  const uploadDocument = useUploadDocument();
  const { showToast } = useToast();
  const { isAdvanced } = useEditorMode();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [exportTarget, setExportTarget] = useState<ExportTarget | null>(null);

  if (!projectId) {
    return (
      <div className="ui-stack">
        <PageHeader
          title={appCopy.projectDetail.missingIdTitle}
          breadcrumbs={[
            { label: appCopy.projectDetail.backToProjects, href: "/app/projetos" },
            { label: appCopy.projectDetail.titlePrefix },
          ]}
        />
        <EmptyState
          icon={<FolderOpenIcon size={18} />}
          title={appCopy.projectDetail.missingIdTitle}
          description={appCopy.projectDetail.missingIdDescription}
          primaryAction={
            <Button component={Link} href="/app/projetos" variant="contained">
              {appCopy.projectDetail.backToProjects}
            </Button>
          }
        />
      </div>
    );
  }

  async function handleFileSelect(file: File) {
    try {
      const doc = await uploadDocument.mutateAsync({ projectId, file });
      router.push(`/app/editor?doc=${encodeURIComponent(doc.id)}`);
    } catch (cause) {
      showToast({
        message: cause instanceof V2ApiError ? cause.message : "Não foi possível enviar o arquivo.",
        severity: "error",
      });
    }
  }

  if (project.isPending) {
    return (
      <div className="ui-loading" role="status">
        <CircularProgress size={18} />
        <span className="caption-2">Carregando projeto…</span>
      </div>
    );
  }

  if (project.isError || !project.data) {
    return (
      <div className="ui-stack ui-stack-tight">
        <Alert severity="error">
          {project.error instanceof V2ApiError ? project.error.message : "Projeto não encontrado."}
        </Alert>
        <div>
          <Button component={Link} href="/app/projetos" variant="outlined">
            {appCopy.projectDetail.backToProjects}
          </Button>
        </div>
      </div>
    );
  }

  const data = project.data;

  return (
    <div className="ui-stack">
      <PageHeader
        title={data.name}
        description={appCopy.projectDetail.subtitle}
        breadcrumbs={[
          { label: appCopy.projectDetail.backToProjects, href: "/app/projetos" },
          { label: data.name },
        ]}
        actions={
          <>
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,.png,.jpg,.jpeg,.webp"
              hidden
              onChange={(event) => {
                const file = event.currentTarget.files?.[0];
                if (file) void handleFileSelect(file);
                event.currentTarget.value = "";
              }}
            />
            <Button
              type="button"
              variant="contained"
              disabled={uploadDocument.isPending}
              onClick={() => fileInputRef.current?.click()}
            >
              {uploadDocument.isPending ? "Enviando…" : "Enviar arquivo"}
            </Button>
          </>
        }
      />

      <section className="ui-section">
        <h2 className="title-3">{appCopy.projectDetail.documentsHeading}</h2>
        {data.documents.length === 0 ? (
          <p className="caption-2">{appCopy.projectDetail.documentsEmpty}</p>
        ) : (
          <div className="ui-rows">
            {data.documents.map((doc) => (
              <div
                key={doc.id}
                className="ui-row"
              >
                <div className="ui-row-copy">
                  <div className="ui-row-title">
                    <span className="title-4">{doc.filename_display}</span>
                    <StatusBadge
                      status={mapDocStatus(doc.status)}
                      label={
                        doc.status === "archived"
                          ? appCopy.projectDetail.archivedHint
                          : doc.status === "inspecting"
                            ? "Analisando"
                            : undefined
                      }
                    />
                  </div>
                  <span className="caption-5">
                    {doc.source_format.toUpperCase()} · {doc.page_count === 1 ? "1 página" : `${doc.page_count} páginas`}
                  </span>
                </div>
                <div className="ui-actions">
                  {doc.status === "archived" ? (
                    <Button
                      type="button"
                      size="small"
                      variant="outlined"
                      onClick={() => fileInputRef.current?.click()}
                    >
                      Reenviar arquivo
                    </Button>
                  ) : (
                    <Button
                      component={Link}
                      href={`/app/editor?doc=${encodeURIComponent(doc.id)}`}
                      size="small"
                      variant="outlined"
                    >
                      Abrir no editor
                    </Button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="ui-section">
        <h2 className="title-3">{appCopy.projectDetail.logosHeading}</h2>
        {data.assets.length === 0 ? (
          <p className="caption-2">{appCopy.projectDetail.logosEmpty}</p>
        ) : (
          <div className="ui-card-grid">
            {data.assets.map((asset) => (
              <LogoTile
                key={asset.id}
                name={asset.name}
                previewUrl={resolveApiMediaUrl(asset.preview_url) ?? ""}
                subtitle={isAdvanced ? asset.strategy : undefined}
                onExport={() =>
                  setExportTarget({
                    kind: "asset",
                    id: asset.id,
                    name: asset.name,
                    svgUrl: asset.svg_url,
                    previewUrl: asset.preview_url,
                  })
                }
              />
            ))}
          </div>
        )}
      </section>

      <section className="ui-section">
        <h2 className="title-3">{appCopy.projectDetail.jobsHeading}</h2>
        {data.jobs.length === 0 ? (
          <p className="caption-2">{appCopy.projectDetail.jobsEmpty}</p>
        ) : (
          <div className="ui-rows">
            {data.jobs.map((job) => (
              <div
                key={job.id}
                className="ui-row"
              >
                <div className="ui-row-title">
                  <StatusBadge status={mapJobStatus(job.status)} />
                  <span className="caption-2 tabular-nums">
                    {job.finished} de {job.total} regiões
                  </span>
                  <span className="caption-5 tabular-nums">
                    {new Intl.DateTimeFormat("pt-BR", {
                      dateStyle: "short",
                      timeStyle: "short",
                    }).format(new Date(job.created_at))}
                  </span>
                </div>
                {job.document_id ? (
                  <Button
                    component={Link}
                    href={`/app/editor?doc=${encodeURIComponent(job.document_id)}&job=${encodeURIComponent(job.id)}`}
                    size="small"
                    variant="outlined"
                  >
                    Ver no editor
                  </Button>
                ) : null}
              </div>
            ))}
          </div>
        )}
      </section>

      <ExportDrawer
        open={Boolean(exportTarget)}
        target={exportTarget}
        isAdvanced={isAdvanced}
        onClose={() => setExportTarget(null)}
      />
    </div>
  );
}

export default function ProjetoPage() {
  return (
    <Suspense fallback={<p className="body-3" role="status">{appCopy.sessionLoading}</p>}>
      <ProjetoContent />
    </Suspense>
  );
}
