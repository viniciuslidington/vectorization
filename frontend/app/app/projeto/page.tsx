"use client";

import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import { FolderOpenIcon } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { appCopy } from "../../../content/app.pt-BR";
import { EmptyState, PageHeader, StatusBadge } from "../../../ui";

function ProjetoContent() {
  const searchParams = useSearchParams();
  const projectId = searchParams.get("id")?.trim() ?? "";

  if (!projectId) {
    return (
      <div style={{ display: "grid", gap: "1.5rem" }}>
        <PageHeader
          title={appCopy.projectDetail.missingIdTitle}
          breadcrumbs={[
            { label: appCopy.projectDetail.backToProjects, href: "/app/projetos" },
            { label: appCopy.projectDetail.titlePrefix },
          ]}
        />
        <EmptyState
          icon={<FolderOpenIcon size={26} weight="duotone" />}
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

  return (
    <div style={{ display: "grid", gap: "1.5rem" }}>
      <PageHeader
        title={`${appCopy.projectDetail.titlePrefix} (${projectId})`}
        description={appCopy.projectDetail.subtitle}
        breadcrumbs={[
          { label: appCopy.projectDetail.backToProjects, href: "/app/projetos" },
          { label: projectId },
        ]}
        actions={<StatusBadge status="ready" />}
      />

      <Paper sx={{ p: 5, display: "grid", gap: 2 }}>
        <h2 className="title-3">{appCopy.projectDetail.documentsHeading}</h2>
        <p className="caption-2">{appCopy.projectDetail.documentsEmpty}</p>
      </Paper>

      <Paper sx={{ p: 5, display: "grid", gap: 2 }}>
        <h2 className="title-3">{appCopy.projectDetail.logosHeading}</h2>
        <p className="caption-2">{appCopy.projectDetail.logosEmpty}</p>
      </Paper>

      <Paper sx={{ p: 5, display: "grid", gap: 2 }}>
        <h2 className="title-3">{appCopy.projectDetail.jobsHeading}</h2>
        <p className="caption-2">{appCopy.projectDetail.jobsEmpty}</p>
      </Paper>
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
