"use client";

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
import { Suspense, useEffect, useRef, useState } from "react";
import { appCopy } from "../../../content/app.pt-BR";
import { V2ApiError } from "../../../lib/api/client";
import {
  useCreateProject,
  useDeleteProject,
  useProjects,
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

  const projects = useProjects({ q: query || undefined, limit: 48 });
  const createProject = useCreateProject();
  const renameProject = useRenameProject();
  const deleteProject = useDeleteProject();

  const [createOpen, setCreateOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [renameTarget, setRenameTarget] = useState<ProjectSummary | null>(null);
  const [renameValue, setRenameValue] = useState("");

  const [pendingDeletes, setPendingDeletes] = useState<Record<string, boolean>>({});
  const deleteTimers = useRef<Map<string, ReturnType<typeof setTimeout>>>(new Map());

  useEffect(() => {
    setSearchInput(query);
  }, [query]);

  useEffect(() => {
    const timers = deleteTimers.current;
    return () => {
      for (const timer of timers.values()) {
        clearTimeout(timer);
      }
      timers.clear();
    };
  }, []);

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
    setPendingDeletes((prev) => ({ ...prev, [project.id]: true }));
    const existing = deleteTimers.current.get(project.id);
    if (existing) clearTimeout(existing);

    const timer = setTimeout(() => {
      deleteTimers.current.delete(project.id);
      void deleteProject
        .mutateAsync(project.id)
        .catch((cause) => {
          setPendingDeletes((prev) => {
            const next = { ...prev };
            delete next[project.id];
            return next;
          });
          showToast({
            message: cause instanceof V2ApiError ? cause.message : "Não foi possível excluir o projeto.",
            severity: "error",
          });
        });
    }, 10_000);

    deleteTimers.current.set(project.id, timer);

    showToast({
      message: `Projeto "${project.name}" excluído.`,
      severity: "info",
      durationMs: 10_000,
      actionLabel: "Desfazer",
      onAction: () => {
        const active = deleteTimers.current.get(project.id);
        if (active) {
          clearTimeout(active);
          deleteTimers.current.delete(project.id);
        }
        setPendingDeletes((prev) => {
          const next = { ...prev };
          delete next[project.id];
          return next;
        });
        showToast({ message: `Exclusão de "${project.name}" desfeita.`, severity: "success" });
      },
    });
  }

  const visibleItems = (projects.data?.items ?? []).filter((item) => !pendingDeletes[item.id]);

  return (
    <div style={{ display: "grid", gap: "1.5rem" }}>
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

      <form
        onSubmit={handleSearchSubmit}
        style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem", alignItems: "center" }}
      >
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
        <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }} role="status">
          <CircularProgress size={20} />
          <span className="body-3">Carregando projetos…</span>
        </div>
      ) : visibleItems.length > 0 ? (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 17rem), 1fr))",
            gap: "1rem",
          }}
        >
          {visibleItems.map((project) => (
            <ProjectCard
              key={project.id}
              id={project.id}
              name={project.name}
              documentCount={project.document_count}
              assetCount={project.asset_count}
              updatedAt={project.updated_at}
              thumbnailUrl={project.thumbnail_url}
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
          icon={<FolderOpenIcon size={26} weight="duotone" />}
          title={appCopy.projects.emptyTitle}
          description={query ? `${appCopy.projects.emptyFiltered} ("${query}")` : appCopy.projects.emptyDescription}
          primaryAction={
            <Button component={Link} href="/app" variant="contained">
              {appCopy.projects.goHome}
            </Button>
          }
        />
      )}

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
