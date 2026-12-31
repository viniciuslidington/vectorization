"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import TextField from "@mui/material/TextField";
import { FolderOpenIcon, PlusIcon } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { appCopy } from "../../../content/app.pt-BR";
import {
  PROJECT_DELETION_DELAY_MS,
  scheduleProjectDeletion,
  undoProjectDeletion,
  useDeletedProjectIds,
} from "../../../features/app/pending-project-deletions";
import { resolveApiMediaUrl } from "../../../features/editor/media-url";
import { V2ApiError } from "../../../lib/api/client";
import {
  useCreateProject,
  useDeleteProject,
  useProjectPages,
  useRenameProject,
} from "../../../lib/api/hooks";
import type { ProjectSummary } from "../../../lib/api/types";
import { EmptyState, PageHeader, ProjectCard, useToast } from "../../../ui";

function ProjetosContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const query = searchParams.get("q")?.trim() ?? "";
  const [searchInput, setSearchInput] = useState(query);
  const { showToast } = useToast();

  const projects = useProjectPages({ q: query || undefined, limit: 48 });
  const createProject = useCreateProject();
  const renameProject = useRenameProject();
  const deleteProject = useDeleteProject();

  const [createOpen, setCreateOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [renameTarget, setRenameTarget] = useState<ProjectSummary | null>(null);
  const [renameValue, setRenameValue] = useState("");

  const deletedIds = useDeletedProjectIds();

  useEffect(() => {
    setSearchInput(query);
  }, [query]);

  function handleSearchSubmit(event: React.FormEvent) {
    event.preventDefault();
    const trimmed = searchInput.trim();
    router.push(trimmed ? `/app/projetos?q=${encodeURIComponent(trimmed)}` : "/app/projetos");
  }

  async function handleCreateSubmit(event: React.FormEvent) {
    event.preventDefault();
    const trimmed = newName.trim();
    if (!trimmed) return;
    try {
      const created = await createProject.mutateAsync({ name: trimmed });
      setCreateOpen(false);
      setNewName("");
      showToast({ message: `Projeto "${created.name}" criado.`, severity: "success" });
    } catch (cause) {
      showToast({
        message: cause instanceof V2ApiError ? cause.message : "Não foi possível criar o projeto.",
        severity: "error",
      });
    }
  }

  async function handleRenameSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!renameTarget) return;
    const trimmed = renameValue.trim();
    if (!trimmed) return;
    try {
      await renameProject.mutateAsync({ projectId: renameTarget.id, body: { name: trimmed } });
      setRenameTarget(null);
      showToast({ message: "Projeto renomeado.", severity: "success" });
    } catch (cause) {
      showToast({
        message: cause instanceof V2ApiError ? cause.message : "Não foi possível renomear o projeto.",
        severity: "error",
      });
    }
  }

  function scheduleDelete(project: ProjectSummary) {
    scheduleProjectDeletion(
      project.id,
      () => deleteProject.mutateAsync(project.id),
      (cause) =>
        showToast({
          message: cause instanceof V2ApiError ? cause.message : "Não foi possível excluir o projeto.",
          severity: "error",
        }),
    );

    showToast({
      message: `Projeto "${project.name}" excluído.`,
      severity: "info",
      durationMs: PROJECT_DELETION_DELAY_MS,
      actionLabel: "Desfazer",
      onAction: () => {
        if (undoProjectDeletion(project.id)) {
          showToast({ message: `Exclusão de "${project.name}" desfeita.`, severity: "success" });
        } else {
          showToast({ message: `"${project.name}" já foi excluído.`, severity: "warning" });
        }
      },
    });
  }

  const visibleItems = (projects.data?.pages.flatMap((page) => page.items) ?? []).filter(
    (item) => !deletedIds.has(item.id),
  );

  return (
    <div className="ui-stack">
      <PageHeader
        title={appCopy.projects.title}
        description={appCopy.projects.subtitle}
        actions={
          <Button type="button" variant="contained" onClick={() => setCreateOpen(true)}>
            <PlusIcon size={16} aria-hidden="true" />
            {appCopy.projects.newProject}
          </Button>
        }
      />

      <form onSubmit={handleSearchSubmit} className="ui-actions">
        <TextField
          size="small"
          label="Buscar projetos"
          placeholder="Nome do projeto…"
          value={searchInput}
          onChange={(event) => setSearchInput(event.target.value)}
          sx={{ minWidth: "16rem" }}
        />
        <Button type="submit" variant="outlined">
          Buscar
        </Button>
        {query ? (
          <Button type="button" variant="text" onClick={() => router.push("/app/projetos")}>
            Limpar filtro
          </Button>
        ) : null}
      </form>

      {projects.isPending ? (
        <div className="ui-loading" role="status">
          <CircularProgress size={18} />
          <span className="caption-2">Carregando projetos…</span>
        </div>
      ) : visibleItems.length > 0 ? (
        <div className="ui-card-grid">
          {visibleItems.map((project) => (
            <ProjectCard
              key={project.id}
              id={project.id}
              name={project.name}
              documentCount={project.document_count}
              assetCount={project.asset_count}
              updatedAt={project.updated_at}
              thumbnailUrl={resolveApiMediaUrl(project.thumbnail_url)}
              onRename={() => {
                setRenameTarget(project);
                setRenameValue(project.name);
              }}
              onDelete={() => scheduleDelete(project)}
            />
          ))}
        </div>
      ) : (
        <EmptyState
          icon={<FolderOpenIcon size={18} />}
          title={appCopy.projects.emptyTitle}
          description={query ? `${appCopy.projects.emptyFiltered} ("${query}")` : appCopy.projects.emptyDescription}
          primaryAction={
            <Button component={Link} href="/app" variant="contained">
              {appCopy.projects.goHome}
            </Button>
          }
        />
      )}

      {projects.isFetchNextPageError ? (
        <Alert severity="error">{appCopy.projects.loadMoreError}</Alert>
      ) : null}
      {projects.hasNextPage ? (
        <Button
          type="button"
          variant="outlined"
          loading={projects.isFetchingNextPage}
          onClick={() => void projects.fetchNextPage()}
          sx={{ justifySelf: "center" }}
        >
          {appCopy.projects.loadMore}
        </Button>
      ) : null}

      <Dialog open={createOpen} onClose={() => setCreateOpen(false)} fullWidth maxWidth="xs">
        <form onSubmit={(event) => void handleCreateSubmit(event)}>
          <DialogTitle>{appCopy.projects.newProject}</DialogTitle>
          <DialogContent>
            <TextField
              autoFocus
              fullWidth
              margin="dense"
              label="Nome do projeto"
              value={newName}
              onChange={(event) => setNewName(event.target.value)}
            />
          </DialogContent>
          <DialogActions>
            <Button type="button" onClick={() => setCreateOpen(false)}>
              Cancelar
            </Button>
            <Button type="submit" variant="contained" disabled={!newName.trim() || createProject.isPending}>
              Criar
            </Button>
          </DialogActions>
        </form>
      </Dialog>

      <Dialog open={Boolean(renameTarget)} onClose={() => setRenameTarget(null)} fullWidth maxWidth="xs">
        <form onSubmit={(event) => void handleRenameSubmit(event)}>
          <DialogTitle>Renomear projeto</DialogTitle>
          <DialogContent>
            <TextField
              autoFocus
              fullWidth
              margin="dense"
              label="Novo nome"
              value={renameValue}
              onChange={(event) => setRenameValue(event.target.value)}
            />
          </DialogContent>
          <DialogActions>
            <Button type="button" onClick={() => setRenameTarget(null)}>
              Cancelar
            </Button>
            <Button type="submit" variant="contained" disabled={!renameValue.trim() || renameProject.isPending}>
              Salvar
            </Button>
          </DialogActions>
        </form>
      </Dialog>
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
