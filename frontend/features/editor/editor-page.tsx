"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import FormControlLabel from "@mui/material/FormControlLabel";
import Switch from "@mui/material/Switch";
import {
  ArrowCounterClockwiseIcon,
  ArrowClockwiseIcon,
  ClockCounterClockwiseIcon,
  FileXIcon,
  KeyboardIcon,
  PlayIcon,
} from "@phosphor-icons/react/ssr";
import dynamic from "next/dynamic";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { V2ApiError, createIdempotencyKey } from "../../lib/api/client";
import {
  useCancelJob,
  useCreateJob,
  useDeleteDocument,
  useDocument,
  useJob,
  useSelection,
  useUploadDocument,
} from "../../lib/api/hooks";
import type { Background, Box } from "../../lib/api/types";
import { FileDropzone, KeyboardHint, PageHeader, StatusBadge, useToast } from "../../ui";
import type { ExportTarget } from "./areas/export-drawer";
import { PageCanvas } from "./areas/page-canvas";
import { RegionsSidebar } from "./areas/regions-sidebar";

const ExportDrawer = dynamic(() => import("./areas/export-drawer").then((m) => m.ExportDrawer), { ssr: false });
const ProcessingPanel = dynamic(() => import("./areas/processing-panel").then((m) => m.ProcessingPanel), {
  ssr: false,
});
const ResultsPanel = dynamic(() => import("./areas/results-panel").then((m) => m.ResultsPanel), { ssr: false });
const HistoryDialog = dynamic(() => import("./areas/editor-dialogs").then((m) => m.HistoryDialog), { ssr: false });
const ShortcutsDialog = dynamic(() => import("./areas/editor-dialogs").then((m) => m.ShortcutsDialog), { ssr: false });
import { WorkflowProgress } from "./panels/workflow-progress";
import type { WorkflowStep } from "./panels/workflow-progress";
import { deriveEditorStep, editorUiReducer, initialEditorUiState } from "./state/editor-machine";
import { useEditorMode } from "./state/preferences";
import { MAX_JOB_REGIONS, useSelectionDraft } from "./state/selection-draft";
import "./workspace.css";
import "./results.css";

function toBox(bbox: number[]): Box {
  return [bbox[0] ?? 0, bbox[1] ?? 0, bbox[2] ?? 1, bbox[3] ?? 1];
}

/** Starts from a clean state for each document, so nothing of the previous one is carried over. */
export function EditorPage() {
  const docId = useSearchParams().get("doc")?.trim() || null;
  return <EditorWorkspace key={docId ?? "upload"} docId={docId} />;
}

function EditorWorkspace({ docId }: { docId: string | null }) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { showToast } = useToast();
  const { isAdvanced, setMode } = useEditorMode();

  const jobIdFromUrl = searchParams.get("job")?.trim() || null;
  const regionParam = searchParams.get("regiao")?.trim() || null;

  const [activeJobId, setActiveJobId] = useState<string | null>(jobIdFromUrl);
  useEffect(() => {
    setActiveJobId(jobIdFromUrl);
  }, [jobIdFromUrl]);
  const jobId = activeJobId;

  const [ui, dispatch] = useReducer(editorUiReducer, initialEditorUiState);
  const [exportTarget, setExportTarget] = useState<ExportTarget | null>(null);
  const [errorMessage, setErrorMessage] = useState("");
  const pendingKeyRef = useRef<{ revision: number; key: string } | null>(null);

  const documentQuery = useDocument(docId, { enabled: Boolean(docId) });
  const selectionQuery = useSelection(docId, {
    enabled: Boolean(docId) && documentQuery.data?.status === "ready",
  });
  const jobQuery = useJob(jobId, { enabled: Boolean(jobId) });

  const uploadMutation = useUploadDocument();
  const deleteDocumentMutation = useDeleteDocument();
  const createJobMutation = useCreateJob();
  const cancelJobMutation = useCancelJob();

  const updateUrlParams = useCallback(
    (updates: { doc?: string | null; job?: string | null; regiao?: string | null }) => {
      if (typeof window === "undefined") return;
      const url = new URL(window.location.href);
      for (const [k, v] of Object.entries(updates)) {
        if (v) url.searchParams.set(k, v);
        else url.searchParams.delete(k);
      }
      const next = `${url.pathname}${url.search}`;
      window.history.replaceState(null, "", next);
    },
    [],
  );

  const handleRegionFocusChange = useCallback(
    (regionId: string | undefined) => {
      updateUrlParams({ regiao: regionId ?? null });
    },
    [updateUrlParams],
  );

  const draft = useSelectionDraft(
    documentQuery.data,
    selectionQuery.data ?? documentQuery.data?.selection,
    regionParam,
    handleRegionFocusChange,
  );

  const job = jobQuery.data;
  const step = deriveEditorStep({
    hasDocument: Boolean(docId),
    documentStatus: documentQuery.data?.status,
    jobStatus: job?.status,
    viewResults: ui.viewResults || Boolean(jobId && (job?.status === "completed" || job?.status === "partial")),
  });

  useEffect(() => {
    if (job && (job.status === "completed" || job.status === "partial" || job.status === "failed") && !ui.viewResults) {
      dispatch({ type: "SHOW_RESULTS" });
    }
  }, [job, ui.viewResults]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      const inInput =
        target &&
        (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT" || target.isContentEditable);
      if (inInput) return;

      if (event.key === "?" && isAdvanced) {
        event.preventDefault();
        dispatch({ type: "SET_SHORTCUTS", open: !ui.shortcutsOpen });
      } else if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "z" && !event.shiftKey) {
        if (draft.canUndo) {
          event.preventDefault();
          draft.undo();
        }
      } else if (
        (event.metaKey || event.ctrlKey) &&
        ((event.key.toLowerCase() === "z" && event.shiftKey) || event.key.toLowerCase() === "y")
      ) {
        if (draft.canRedo) {
          event.preventDefault();
          draft.redo();
        }
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [draft, isAdvanced, ui.shortcutsOpen]);

  async function handleUpload(file: File) {
    setErrorMessage("");
    try {
      const doc = await uploadMutation.mutateAsync({
        projectId: documentQuery.data?.project_id,
        file,
      });
      router.replace(`/app/editor?doc=${encodeURIComponent(doc.id)}`);
    } catch (cause) {
      setErrorMessage(cause instanceof V2ApiError ? cause.message : "Não foi possível enviar o arquivo.");
    }
  }

  async function handleSave() {
    setErrorMessage("");
    try {
      await draft.saveSelection();
      showToast({ message: "Seleção salva.", severity: "success" });
    } catch (cause) {
      setErrorMessage(cause instanceof V2ApiError ? cause.message : "Não foi possível salvar a seleção.");
    }
  }

  async function handleProcess() {
    if (!documentQuery.data || !draft.enabledCount || draft.tooManyRegions) return;
    setErrorMessage("");
    try {
      const saved = await draft.saveSelection();
      if (!saved) return;
      if (pendingKeyRef.current?.revision !== saved.revision) {
        pendingKeyRef.current = { revision: saved.revision, key: createIdempotencyKey() };
      }
      const createdJob = await createJobMutation.mutateAsync({
        body: {
          document_id: documentQuery.data.id,
          revision: saved.revision,
        },
        idempotencyKey: pendingKeyRef.current.key,
      });
      pendingKeyRef.current = null;
      dispatch({ type: "SHOW_EDITING" });
      setActiveJobId(createdJob.id);
      updateUrlParams({ job: createdJob.id });
    } catch (cause) {
      setErrorMessage(cause instanceof V2ApiError ? cause.message : "Não foi possível iniciar o processamento.");
    }
  }

  async function handleRecoverBackground(regionId: string, background: Background) {
    if (!documentQuery.data) return;
    // A job opened from the history can have regions that were edited since.
    if (!draft.regions.some((r) => r.id === regionId)) {
      showToast({
        message: "A seleção mudou depois deste processamento. Volte aos ajustes para reprocessar este logo.",
        severity: "warning",
      });
      return;
    }
    // Every enabled region is processed and counted, so only this one stays enabled.
    const updated = draft.regions.map((r) =>
      r.id === regionId ? { ...r, background, enabled: true } : { ...r, enabled: false },
    );
    try {
      const saved = await draft.saveSelection(updated);
      if (!saved) return;
      const createdJob = await createJobMutation.mutateAsync({
        body: { document_id: documentQuery.data.id, revision: saved.revision },
      });
      dispatch({ type: "SHOW_EDITING" });
      setActiveJobId(createdJob.id);
      updateUrlParams({ job: createdJob.id, regiao: saved.regions.find((r) => r.enabled)?.id });
      if (draft.enabledCount > 1) {
        showToast({
          message: "Reprocessando só este logo. Os já aprovados continuam na biblioteca.",
          severity: "info",
        });
      }
    } catch (cause) {
      showToast({
        message: cause instanceof V2ApiError ? cause.message : "Não foi possível reprocessar a região.",
        severity: "error",
      });
    }
  }

  async function handleDiscardDocument() {
    if (!documentQuery.data) return;
    try {
      await deleteDocumentMutation.mutateAsync({
        documentId: documentQuery.data.id,
        projectId: documentQuery.data.project_id,
      });
      router.replace("/app/editor");
    } catch (cause) {
      setErrorMessage(cause instanceof V2ApiError ? cause.message : "Não foi possível descartar o documento.");
    }
  }

  const doc = documentQuery.data;
  const page = draft.page;
  const selectedOrigin =
    draft.selected?.origin_ids.length === 1
      ? page?.detection.instances.find((origin) => origin.id === draft.selected?.origin_ids[0])
      : undefined;
  const ambiguousWholeImage =
    selectedOrigin?.status === "needs_review" &&
    selectedOrigin.bbox.every((value, index) => value === (index < 2 ? 0 : 1));
  const canConfirmCrop = Boolean(
    doc &&
      doc.source_format !== "pdf" &&
      draft.visible.length === 1 &&
      page?.detection.instances.length === 1 &&
      selectedOrigin?.status === "needs_review" &&
      !draft.selected?.confirmed &&
      draft.selected?.bbox.every((value, index) => value === selectedOrigin.bbox[index]),
  );
  const canUseWholeImage = Boolean(
    doc && doc.source_format !== "pdf" && draft.visible.length === 1 && !ambiguousWholeImage,
  );

  const workflowStep: WorkflowStep =
    step === "upload" || step === "inspecting"
      ? "upload"
      : step === "processing"
        ? "process"
        : step === "results"
          ? "export"
          : "edit";

  let stepHint = "Escolha um PDF ou uma imagem com seu logo.";
  if (step === "inspecting") {
    stepHint = "Detectando logos no seu arquivo.";
  } else if (step === "editing" && doc) {
    stepHint = draft.enabledCount
      ? "Confira as regiões marcadas. Vetorizar salva os ajustes e inicia o processamento."
      : "Marque uma região ou desenhe um recorte na prévia para continuar.";
    if (!doc.candidate_count) stepHint = "Nenhum logo foi detectado. Escolha outro arquivo.";
    if (draft.tooManyRegions) stepHint = `Reduza a seleção a ${MAX_JOB_REGIONS} regiões para continuar.`;
  } else if (step === "processing") {
    stepHint = "Acompanhe o progresso por região e estágio.";
  } else if (step === "results") {
    stepHint = "Escolha o tamanho e o formato do logo aprovado.";
  }

  const combinedError = errorMessage || draft.draftError;

  return (
    <div className="workbench">
      <PageHeader
        title={doc ? doc.filename_display : "Editor de vetorização"}
        breadcrumbs={[
          { label: "Projetos", href: "/app/projetos" },
          ...(doc ? [{ label: "Projeto", href: `/app/projeto?id=${encodeURIComponent(doc.project_id)}` }] : []),
          { label: doc ? doc.filename_display : "Editor" },
        ]}
        actions={
          <div className="ui-actions">
            <FormControlLabel
              control={
                <Switch
                  checked={isAdvanced}
                  onChange={(event) => setMode(event.target.checked ? "advanced" : "simple")}
                  slotProps={{ input: { "aria-label": "Modo avançado" } }}
                />
              }
              label="Modo avançado"
            />
            {isAdvanced ? (
              <Button
                type="button"
                size="small"
                variant="text"
                onClick={() => dispatch({ type: "SET_SHORTCUTS", open: true })}
              >
                <KeyboardIcon size={16} aria-hidden="true" />
                Atalhos <KeyboardHint keys={["?"]} />
              </Button>
            ) : null}
          </div>
        }
      />

      <WorkflowProgress step={workflowStep} hint={stepHint} />

      {combinedError ? <Alert severity="error">{combinedError}</Alert> : null}

      {!docId ? (
        <FileDropzone
          title="Arraste um PDF ou imagem"
          subtitle="ou escolha um arquivo do seu computador (PDF, PNG, JPEG ou WebP até 25 MiB)"
          buttonLabel={uploadMutation.isPending ? "Enviando arquivo…" : "Escolher arquivo"}
          busy={uploadMutation.isPending}
          onSelectFile={(file) => void handleUpload(file)}
        />
      ) : documentQuery.isPending ? (
        <div className="ui-section ui-loading" role="status">
          <CircularProgress size={18} />
          <span className="caption-2">Carregando documento…</span>
        </div>
      ) : documentQuery.isError || !doc ? (
        <Alert severity="error">
          {documentQuery.error instanceof V2ApiError
            ? documentQuery.error.message
            : "Não foi possível carregar o documento."}
        </Alert>
      ) : doc.status === "inspecting" ? (
        <div className="ui-section ui-loading" role="status">
          <CircularProgress size={18} />
          <div>
            <p className="title-4">Analisando documento…</p>
            <p className="caption-2">Detectando regiões e gerando prévias de alta resolução</p>
          </div>
        </div>
      ) : doc.status === "archived" ? (
        <div className="ui-stack">
          <div className="ui-row-title">
            <StatusBadge status="review" label="Arquivado" />
            <p className="body-2">O arquivo original expirou e foi arquivado. Envie novamente para reprocessar.</p>
          </div>
          <FileDropzone
            title="Reenviar arquivo para este projeto"
            busy={uploadMutation.isPending}
            onSelectFile={(file) => void handleUpload(file)}
          />
        </div>
      ) : step === "processing" && job ? (
        <ProcessingPanel
          job={job}
          pollError={jobQuery.isError ? "Não foi possível atualizar o andamento." : undefined}
          cancelling={cancelJobMutation.isPending}
          onRetryPoll={() => void jobQuery.refetch()}
          onCancel={() => void cancelJobMutation.mutateAsync(job.id)}
          onBackToEdit={() => {
            dispatch({ type: "SHOW_EDITING" });
            setActiveJobId(null);
            updateUrlParams({ job: null });
          }}
        />
      ) : step === "results" && job ? (
        <ResultsPanel
          job={job}
          pages={doc.pages}
          selection={selectionQuery.data ?? doc.selection}
          isAdvanced={isAdvanced}
          surface={ui.surface}
          onSetSurface={(surface) => dispatch({ type: "SET_SURFACE", surface })}
          onBackToEdit={(focusRegionId) => {
            if (focusRegionId) draft.setActive(focusRegionId);
            dispatch({ type: "SHOW_EDITING" });
            setActiveJobId(null);
            updateUrlParams({ job: null, regiao: focusRegionId ?? draft.active ?? null });
          }}
          onRecoverBackground={(regionId, bg) => void handleRecoverBackground(regionId, bg)}
          onExport={(target) => setExportTarget(target)}
        />
      ) : (
        <>
          <div className="document-bar">
            <div className="document-meta">
              <p className="caption-2">
                {draft.enabledCount} de {doc.candidate_count} regiões selecionadas
                {draft.pendingChanges ? " · Ajustes por salvar" : ""}
              </p>
              {draft.tooManyRegions ? (
                <p className="limit-message caption-2" role="status">
                  Selecione até {MAX_JOB_REGIONS} regiões por processamento.
                </p>
              ) : null}
            </div>

            <div className="ui-actions">
              <Button type="button" size="small" variant="text" disabled={!draft.canUndo} onClick={draft.undo}>
                <ArrowCounterClockwiseIcon size={16} aria-hidden="true" />
                Desfazer
              </Button>
              <Button type="button" size="small" variant="text" disabled={!draft.canRedo} onClick={draft.redo}>
                <ArrowClockwiseIcon size={16} aria-hidden="true" />
                Refazer
              </Button>
              {isAdvanced ? (
                <Button
                  type="button"
                  size="small"
                  variant="text"
                  onClick={() => dispatch({ type: "SET_HISTORY", open: true })}
                >
                  <ClockCounterClockwiseIcon size={16} aria-hidden="true" />
                  Histórico
                </Button>
              ) : null}
              {job && (job.status === "completed" || job.status === "partial") ? (
                <Button
                  type="button"
                  size="small"
                  variant="outlined"
                  onClick={() => dispatch({ type: "SHOW_RESULTS" })}
                >
                  Ver resultados
                </Button>
              ) : null}
              <Button
                type="button"
                size="small"
                variant="text"
                disabled={deleteDocumentMutation.isPending}
                onClick={() => void handleDiscardDocument()}
              >
                <FileXIcon size={16} aria-hidden="true" />
                Descartar arquivo
              </Button>
              <Button
                type="button"
                variant="outlined"
                disabled={draft.isSaving || !draft.pendingChanges}
                onClick={() => void handleSave()}
              >
                Salvar seleção
              </Button>
              <Button
                type="button"
                variant="contained"
                disabled={draft.isSaving || createJobMutation.isPending || !draft.enabledCount || draft.tooManyRegions}
                onClick={() => void handleProcess()}
              >
                <PlayIcon size={16} aria-hidden="true" />
                {createJobMutation.isPending ? "Iniciando…" : "Vetorizar"}
              </Button>
            </div>
          </div>

          {page ? (
            <div className="workspace-grid">
              <PageCanvas
                key={page.index}
                page={page}
                regions={draft.visible}
                active={draft.active}
                select={(id) => draft.setActive(id)}
                original={ui.showOriginals}
                setOriginal={(value) => dispatch({ type: "SET_ORIGINALS", value })}
                busy={draft.isSaving || createJobMutation.isPending}
                applyCrop={draft.applyCrop}
              />
              <RegionsSidebar
                pages={doc.pages}
                page={page}
                regions={draft.visible}
                active={draft.active}
                selected={draft.selected}
                selectedNumber={draft.visible.findIndex((r) => r.id === draft.active) + 1}
                marked={draft.marked}
                busy={draft.isSaving || createJobMutation.isPending}
                isAdvanced={isAdvanced}
                mergeBlocked={draft.mergeBlocked}
                sharedBackground={draft.sharedBackground}
                values={draft.values}
                pendingBounds={draft.pendingBounds}
                canConfirmCrop={canConfirmCrop}
                canUseWholeImage={canUseWholeImage}
                choosePage={draft.choosePage}
                select={(id) => draft.setActive(id)}
                enable={draft.enable}
                toggleMerge={draft.toggleMerge}
                merge={draft.merge}
                changeAllBackgrounds={draft.changeAllBackgrounds}
                changeBackground={draft.changeBackground}
                editBound={draft.editBound}
                adjust={draft.adjust}
                split={draft.split}
                confirmCrop={draft.confirmCrop}
                useWholeImage={() => draft.applyCrop(toBox([0, 0, 1, 1]))}
              />
            </div>
          ) : null}
        </>
      )}

      <ExportDrawer
        open={Boolean(exportTarget)}
        target={exportTarget}
        isAdvanced={isAdvanced}
        onClose={() => setExportTarget(null)}
      />

      {ui.historyOpen ? (
        <HistoryDialog
          open={ui.historyOpen}
          docId={docId}
          onClose={() => dispatch({ type: "SET_HISTORY", open: false })}
          onRestore={(revision, regions) => {
            draft.restoreSnapshot(regions);
            dispatch({ type: "SET_HISTORY", open: false });
            showToast({ message: `Revisão ${revision} restaurada no rascunho.`, severity: "info" });
          }}
        />
      ) : null}

      {ui.shortcutsOpen ? (
        <ShortcutsDialog
          open={ui.shortcutsOpen}
          onClose={() => dispatch({ type: "SET_SHORTCUTS", open: false })}
        />
      ) : null}
    </div>
  );
}
