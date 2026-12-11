"use client";

import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { appCopy } from "../../../content/app.pt-BR";
import { PageHeader, StatusBadge } from "../../../ui";

function EditorContent() {
  const searchParams = useSearchParams();
  const docId = searchParams.get("doc")?.trim() ?? "";

  return (
    <div style={{ display: "grid", gap: "1.5rem" }}>
      <PageHeader
        title={docId ? `${appCopy.editor.title} (${docId})` : appCopy.editor.title}
        description={appCopy.editor.subtitle}
        breadcrumbs={[
          { label: appCopy.projectDetail.backToProjects, href: "/app/projetos" },
          { label: appCopy.editor.title },
        ]}
        actions={<StatusBadge status="ready" />}
      />

      <Paper sx={{ p: 5, display: "grid", gap: 3 }}>
        <p className="body-3">{docId ? `Documento: ${docId}` : appCopy.editor.missingDocHint}</p>
        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem" }}>
          <Button component={Link} href="/mesa" variant="contained">
            {appCopy.editor.openLegacyMesa}
          </Button>
          <Button component={Link} href="/app/projetos" variant="outlined">
            {appCopy.editor.backToProjects}
          </Button>
        </div>
      </Paper>
    </div>
  );
}

export default function AppEditorPage() {
  return (
    <Suspense fallback={<p className="body-3" role="status">{appCopy.sessionLoading}</p>}>
      <EditorContent />
    </Suspense>
  );
}
