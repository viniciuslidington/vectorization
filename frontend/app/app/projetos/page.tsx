"use client";

import Button from "@mui/material/Button";
import { FolderOpenIcon, PlusIcon } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { appCopy } from "../../../content/app.pt-BR";
import { EmptyState, PageHeader, useToast } from "../../../ui";

function ProjetosContent() {
  const searchParams = useSearchParams();
  const query = searchParams.get("q")?.trim() ?? "";
  const { showToast } = useToast();

  return (
    <div style={{ display: "grid", gap: "1.5rem" }}>
      <PageHeader
        title={appCopy.projects.title}
        description={appCopy.projects.subtitle}
        actions={
          <Button
            type="button"
            variant="contained"
            onClick={() =>
              showToast({
                message: "Criação de projetos pela biblioteca será conectada na Fase F4b.",
                severity: "info",
              })
            }
          >
            <PlusIcon size={16} aria-hidden="true" />
            {appCopy.projects.newProject}
          </Button>
        }
      />

      <EmptyState
        icon={<FolderOpenIcon size={26} weight="duotone" />}
        title={appCopy.projects.emptyTitle}
        description={query ? `${appCopy.projects.emptyFiltered} ("${query}")` : appCopy.projects.emptyDescription}
        primaryAction={
          <Button component={Link} href="/app" variant="contained">
            {appCopy.projects.goHome}
          </Button>
        }
      />
    </div>
  );
}

export default function ProjetosPage() {
  return (
    <Suspense fallback={<p className="body-3" role="status">{appCopy.sessionLoading}</p>}>
      <ProjetosContent />
    </Suspense>
  );
}
