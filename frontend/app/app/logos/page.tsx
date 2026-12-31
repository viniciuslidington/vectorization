"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { ShapesIcon } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { useState } from "react";
import { appCopy } from "../../../content/app.pt-BR";
import { ExportDrawer } from "../../../features/editor/areas/export-drawer";
import type { ExportTarget } from "../../../features/editor/areas/export-drawer";
import { resolveApiMediaUrl } from "../../../features/editor/media-url";
import { useEditorMode } from "../../../features/editor/state/preferences";
import { useAssets, useProjects } from "../../../lib/api/hooks";
import { EmptyState, LogoTile, PageHeader } from "../../../ui";

export default function LogosPage() {
  const [projectFilter, setProjectFilter] = useState("all");
  const [exportTarget, setExportTarget] = useState<ExportTarget | null>(null);
  const { isAdvanced } = useEditorMode();

  const projects = useProjects({ limit: 50 });
  const assets = useAssets({
    projectId: projectFilter === "all" ? undefined : projectFilter,
  });

  const projectNames = new Map((projects.data?.items ?? []).map((p) => [p.id, p.name]));
  const items = assets.data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <div className="ui-stack">
      <PageHeader
        title={appCopy.logos.title}
        description={appCopy.logos.subtitle}
        actions={
          <TextField
            select
            size="small"
            label={appCopy.logos.filterLabel}
            value={projectFilter}
            onChange={(event) => setProjectFilter(event.target.value)}
            sx={{ minWidth: "14rem" }}
          >
            <MenuItem value="all">{appCopy.logos.allProjects}</MenuItem>
            {(projects.data?.items ?? []).map((project) => (
              <MenuItem key={project.id} value={project.id}>
                {project.name}
              </MenuItem>
            ))}
          </TextField>
        }
      />

      {assets.isPending ? (
        <div className="ui-loading" role="status">
          <CircularProgress size={18} />
          <span className="caption-2">Carregando logos…</span>
        </div>
      ) : items.length > 0 ? (
        <div className="ui-card-grid">
          {items.map((asset) => (
            <LogoTile
              key={asset.id}
              name={asset.name}
              previewUrl={resolveApiMediaUrl(asset.preview_url) ?? ""}
              subtitle={projectNames.get(asset.project_id) ?? (isAdvanced ? asset.strategy : undefined)}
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
      ) : (
        <EmptyState
          icon={<ShapesIcon size={18} />}
          title={appCopy.logos.emptyTitle}
          description={appCopy.logos.emptyDescription}
          primaryAction={
            <Button component={Link} href="/app" variant="contained">
              {appCopy.logos.goHome}
            </Button>
          }
        />
      )}

      {assets.isFetchNextPageError ? (
        <Alert severity="error">{appCopy.logos.loadMoreError}</Alert>
      ) : null}
      {assets.hasNextPage ? (
        <Button
          variant="outlined"
          loading={assets.isFetchingNextPage}
          onClick={() => void assets.fetchNextPage()}
          sx={{ justifySelf: "center" }}
        >
          {appCopy.logos.loadMore}
        </Button>
      ) : null}

      <ExportDrawer
        open={Boolean(exportTarget)}
        target={exportTarget}
        isAdvanced={isAdvanced}
        onClose={() => setExportTarget(null)}
      />
    </div>
  );
}
