"use client";

import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import { SparkleIcon } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { useState } from "react";
import { appCopy } from "../../content/app.pt-BR";
import { EmptyState, FileDropzone, PageHeader, UsageMeter, useToast } from "../../ui";

export default function AppHomePage() {
  const { showToast } = useToast();
  const [selectedName, setSelectedName] = useState<string | null>(null);

  return (
    <div style={{ display: "grid", gap: "1.5rem" }}>
      <PageHeader title={appCopy.home.title} description={appCopy.home.subtitle} />

      <FileDropzone
        title={appCopy.home.dropzoneTitle}
        subtitle={appCopy.home.dropzoneSubtitle}
        buttonLabel={appCopy.home.dropzoneButton}
        onSelectFile={(file) => {
          setSelectedName(file.name);
          showToast({
            message: `${file.name}: ${appCopy.home.dropzoneSelectedNotice}`,
            severity: "info",
          });
        }}
      />

      {selectedName ? (
        <Paper sx={{ p: 4, display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 3 }}>
          <div>
            <p className="title-4">{selectedName}</p>
            <p className="caption-2">{appCopy.home.dropzoneSelectedNotice}</p>
          </div>
          <Button component={Link} href="/mesa" variant="outlined" size="small">
            {appCopy.editor.openLegacyMesa}
          </Button>
        </Paper>
      ) : null}

      <Paper sx={{ p: 5, display: "grid", gap: 4 }}>
        <h2 className="title-3">{appCopy.home.usageTitle}</h2>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 16rem), 1fr))",
            gap: "1rem",
          }}
        >
          <UsageMeter label={appCopy.home.usageRegionsLabel} used={0} limit={50} />
          <UsageMeter label={appCopy.home.usageStorageLabel} used={0} limit={200} unit="MiB" />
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

        <EmptyState
          icon={<SparkleIcon size={26} weight="duotone" />}
          title={appCopy.home.firstUse.title}
          description={appCopy.home.firstUse.description}
          steps={appCopy.home.firstUse.steps}
          secondaryAction={
            <Button component={Link} href="/mesa" variant="outlined">
              {appCopy.home.firstUse.sampleAction}
            </Button>
          }
        />
      </section>
    </div>
  );
}
