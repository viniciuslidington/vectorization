"use client";

import Button from "@mui/material/Button";
import Alert from "@mui/material/Alert";
import { ArrowLeftIcon, FileImageIcon, FilePdfIcon, FileXIcon, PlayIcon, StackIcon } from "@phosphor-icons/react/ssr";
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { ApiError, body, isActive, json, outlinedAsset, outlineSuffix, request, requestErrorMessage, uploadDocument } from "../../lib/api";
import type { DocumentView, Job, OutlineStyle, PrintLayout, Result, Selection } from "../../lib/api";
import { rasterizePng, saveDownload } from "./export/download";
import type { ImageSize } from "./export/download";
import { AdjustmentPanel } from "./panels/adjustment-panel";
import { AssetComparison } from "./panels/asset-comparison";
import { resultIssue } from "./panels/labels";
import { ProcessingDialog } from "./panels/processing-dialog";
import { RegionsPanel } from "./panels/regions-panel";
import { ResultsPanel } from "./panels/results-panel";
import { SourcePanel } from "./panels/source-panel";
import { UploadPanel } from "./panels/upload-panel";
import { WorkflowProgress } from "./panels/workflow-progress";
import type { WorkflowStep } from "./panels/workflow-progress";
import { useAsset } from "./use-asset";
import { useJobPolling } from "./use-job-polling";
import { MAX_JOB_REGIONS, useRegionSelection } from "./use-region-selection";
import "./workspace.css";
import "./results.css";

function showSection(heading: HTMLHeadingElement | null) {
  heading?.focus({ preventScroll: true });
  heading?.scrollIntoView({ block: "start" });
}

function isResultsLocation() {
  return new URLSearchParams(window.location.search).get("tela") === "resultados";
}

function setResultsLocation(visible: boolean, replace = false) {
  if (visible === isResultsLocation()) return;
  const url = new URL(window.location.href);
  if (visible) url.searchParams.set("tela", "resultados");
  else url.searchParams.delete("tela");
  if (replace) window.history.replaceState(null, "", url);
  else window.history.pushState(null, "", url);
}

export function Workbench({ accountAction }: { accountAction?: ReactNode }) {
  const pending = useRef<{ revision: number; key: string } | null>(null);
  const lock = useRef(false);
  const documentHeading = useRef<HTMLHeadingElement>(null);
  const resultsHeading = useRef<HTMLHeadingElement>(null);
  const resumeDialog = useRef<HTMLButtonElement>(null);
  const comparisonHeading = useRef<HTMLHeadingElement>(null);
  const printHeading = useRef<HTMLHeadingElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const restoreUploadFocus = useRef(false);
  const [ready, setReady] = useState(false);
  const [token, setToken] = useState<string | null>(null);
  const [document, setDocument] = useState<DocumentView | null>(null);
  const [filename, setFilename] = useState("");
  const [original, setOriginal] = useState(true);
  const [job, setJob] = useState<Job | null>(null);
  const [snapshot, setSnapshot] = useState<Selection | null>(null);
  const [resultsRequested, setResultsRequested] = useState(false);
  const [inspection, setInspection] = useState<{ result: Result; destination: "compare" | "export" } | null>(null);
  const polling = isActive(job?.status);
  const firstApproved = polling ? undefined : job?.regions.find((region) => region.asset_url);
  const hasApproved = Boolean(firstApproved);
  const showResults = hasApproved && resultsRequested;
  const picked = showResults ? inspection?.result ?? firstApproved : undefined;
  const [outlines, setOutlines] = useState(() => new Map<string, OutlineStyle>());
  const [outlineError, setOutlineError] = useState<{ path: string; message: string } | null>(null);
  const pickedOutline = picked?.asset_url ? outlines.get(picked.asset_url) ?? "none" : "none";
  const [surface, setSurface] = useState("checker");
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  const [modalError, setModalError] = useState("");
  const [modalMinimized, setModalMinimized] = useState(false);
  const processButton = useRef<HTMLButtonElement>(null);
  const regions = useRegionSelection(document, token, setError);
  const { page, enabledCount, pendingChanges, tooManyRegions, saveSelection } = regions;
  const selectedOrigin = regions.selected?.origin_ids.length === 1
    ? page?.detection.instances.find((origin) => origin.id === regions.selected?.origin_ids[0])
    : undefined;
  const ambiguousWholeImage = selectedOrigin?.status === "needs_review"
    && selectedOrigin.bbox.every((value, index) => value === (index < 2 ? 0 : 1));
  const canConfirmCrop = document?.source_format !== "pdf"
    && regions.visible.length === 1 && page?.detection.instances.length === 1
    && selectedOrigin?.status === "needs_review" && !regions.selected?.confirmed
    && regions.selected?.bbox.every((value, index) => value === selectedOrigin.bbox[index]);
  const canUseWholeImage = document?.source_format !== "pdf"
    && regions.visible.length === 1 && !ambiguousWholeImage;
  const compared = snapshot?.regions.find((region) => region.id === picked?.region_id);
  const comparedPage = document?.pages.find((item) => item.index === compared?.page_index);
  const previewPath = showResults ? comparedPage?.preview_url : page?.preview_url;
  const preview = useAsset(previewPath, token);
  const svgPath = picked?.asset_url ? outlinedAsset(picked.asset_url, pickedOutline) : null;
  const svg = useAsset(svgPath, token, pickedOutline !== "none");
  const { pollError, clearPollError, retryPolling } = useJobPolling(polling ? job?.id : undefined, token, setJob);
  const documentId = document?.id;
  const showResume = Boolean(job) && !hasApproved && modalMinimized;

  let step: WorkflowStep;
  let stepHint: string;
  if (!document) {
    step = "upload";
    stepHint = uploading ? "Detectando logos no seu arquivo." : "Escolha um PDF ou uma imagem com seu logo.";
  } else if (showResults) {
    step = "export";
    stepHint = "Escolha o tamanho e o formato do logo aprovado.";
  } else if (hasApproved) {
    step = "edit";
    stepHint = "Ajuste a seleção ou abra os resultados da última vetorização.";
  } else if (!job) {
    step = "edit";
    stepHint = enabledCount ? "Confira as regiões marcadas. Processar seleção salva os ajustes e inicia a vetorização."
      : canConfirmCrop ? "Confirme o recorte se ele contém a logomarca inteira."
      : "Marque uma região ou desenhe um recorte na prévia para continuar.";
    if (!document.candidate_count) stepHint = "Nenhum logo foi detectado. Escolha outro arquivo.";
    if (tooManyRegions) stepHint = `Reduza a seleção a ${MAX_JOB_REGIONS} regiões para continuar.`;
  } else {
    step = "process";
    stepHint = polling ? (pollError ? "Use Retomar consulta para atualizar o andamento." : "Acompanhe quantas regiões já foram processadas.")
      : "Nenhum logo ficou disponível. Volte aos ajustes para tentar novamente.";
    if (showResume) stepHint = "Abra Ver processamento para consultar o andamento ou o resultado.";
  }

  useEffect(() => setReady(true), []);

  useEffect(() => {
    // Results belong to the current workbench session, which is held in memory.
    setResultsLocation(false, true);
    function syncLocation() {
      setResultsRequested(isResultsLocation());
    }
    window.addEventListener("popstate", syncLocation);
    return () => window.removeEventListener("popstate", syncLocation);
  }, []);

  useEffect(() => {
    if (hasApproved) {
      setResultsLocation(true);
      setResultsRequested(true);
    }
  }, [hasApproved]);

  useEffect(() => {
    if (!hasApproved && resultsRequested) {
      setResultsLocation(false, true);
      setResultsRequested(false);
    }
  }, [hasApproved, resultsRequested]);

  useEffect(() => {
    if (showResults) {
      showSection(resultsHeading.current);
    } else if (documentId) {
      restoreUploadFocus.current = false;
      documentHeading.current?.focus();
    }
  }, [documentId, showResults]);

  useEffect(() => {
    if (!busy && !documentId && restoreUploadFocus.current) {
      restoreUploadFocus.current = false;
      fileInput.current?.focus();
    }
  }, [busy, documentId]);

  useEffect(() => {
    if (inspection && showResults) {
      showSection(inspection.destination === "export"
        ? printHeading.current ?? comparisonHeading.current : comparisonHeading.current);
    }
  }, [inspection, showResults]);

  async function perform(action: () => Promise<void>, options?: {
    failureMessage?: string;
    reportError?: (message: string) => void;
  }) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (cause) {
      const reportError = options?.reportError ?? setError;
      reportError(options?.failureMessage ?? requestErrorMessage(cause));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  function upload(file: File) {
    void perform(async () => {
      restoreUploadFocus.current = true;
      setUploading(true);
      try {
        const access = token ?? (await json<{ token: string }>("/v1/workspaces", undefined, { method: "POST" })).token;
        setToken(access);
        const next = await uploadDocument(file, access);
        setDocument(next);
        setFilename(file.name);
        regions.loadSelection(next);
      } finally {
        setUploading(false);
      }
    });
  }

  function clearResult() {
    setResultsLocation(false, true);
    setResultsRequested(false);
    setJob(null);
    setSnapshot(null);
    setInspection(null);
    setOutlines(new Map());
    setOutlineError(null);
    clearPollError();
    setModalError("");
    setModalMinimized(false);
  }

  function clearDocument() {
    restoreUploadFocus.current = true;
    setDocument(null);
    regions.loadSelection(null);
    pending.current = null;
    clearResult();
  }

  function start() {
    if (!document || !token || job || !enabledCount || tooManyRegions) return;
    void perform(async () => {
      const selection = await saveSelection();
      if (!selection) return;
      if (pending.current?.revision !== selection.revision) {
        pending.current = { revision: selection.revision, key: crypto.randomUUID() };
      }
      const next = await json<Job>(`/v1/documents/${document.id}/jobs`, token, {
        ...body({ selection_revision: selection.revision }, "POST"),
        headers: { "Content-Type": "application/json", "Idempotency-Key": pending.current.key },
      });
      pending.current = null;
      setSnapshot(selection);
      setJob(next);
    });
  }

  function cancelProcessing() {
    if (!job || !token) return;
    setModalError("");
    void perform(async () => {
      const next = await json<Job>(`/v1/jobs/${job.id}/cancel`, token, { method: "POST" });
      setJob((current) => current?.id === next.id && isActive(current.status) ? next : current);
      clearPollError();
    }, { reportError: setModalError });
  }

  function removeResult(recover = false) {
    if (!job || !token) return;
    const problem = recover && (job.regions.find((region) => resultIssue(region)?.code === "DETECTION_AMBIGUOUS") ?? job.regions[0]);
    setModalError("");
    void perform(async () => {
      await request(`/v1/jobs/${job.id}`, token, { method: "DELETE" });
      if (problem) {
        const region = snapshot?.regions.find((item) => item.id === problem.region_id);
        if (region) {
          regions.choosePage(region.page_index);
          regions.setActive(region.id);
        }
      }
      clearResult();
    }, recover ? { reportError: setModalError } : undefined);
  }

  function download(path: string, name: string) {
    if (!token) return;
    void perform(async () => {
      const blob = await (await request(path, token)).blob();
      saveDownload(blob, name);
    });
  }

  function downloadSvg(path: string, index: number) {
    if (!token) return;
    const outline = outlines.get(path) ?? "none";
    const url = outlinedAsset(path, outline);
    const filename = `logo-${index + 1}${outlineSuffix[outline]}.svg`;
    if (outline === "none") {
      download(url, filename);
      return;
    }
    void perform(async () => {
      setOutlineError(null);
      saveDownload(await (await request(url, token)).blob(), filename);
    }, { reportError: (message) => setOutlineError({ path: url, message }) });
  }

  function downloadPng(size: ImageSize) {
    if (!svg.blob || !job || !picked) return;
    const source = svg.blob;
    const ordinal = job.regions.findIndex((item) => item.region_id === picked.region_id) + 1;
    void perform(async () => {
      const png = await rasterizePng(source, size);
      saveDownload(png, `logo-${ordinal}-${size.width}x${size.height}${outlineSuffix[pickedOutline]}.png`);
    }, { failureMessage: "Não foi possível gerar o PNG. Tente novamente com um tamanho menor." });
  }

  async function downloadPrint(layout: PrintLayout, reportError: (message: string) => void) {
    if (!token || !job || !picked?.asset_url) return;
    const path = picked.asset_url;
    const ordinal = job.regions.findIndex((item) => item.region_id === picked.region_id) + 1;
    await perform(async () => {
      const response = await request(`${path}/print`, token, body({ ...layout, outline: pickedOutline }, "POST"));
      saveDownload(await response.blob(), `logo-${ordinal}-${layout.width_mm}x${layout.height_mm}mm${outlineSuffix[pickedOutline]}.${layout.format}`);
    }, { reportError });
  }

  const SourceIcon = document?.source_format === "pdf" ? FilePdfIcon : FileImageIcon;

  return <div className="workbench">
    <a className="skip-link" href="#workspace">{showResults ? "Ir para os resultados" : "Ir para a mesa de trabalho"}</a>
    <header className="app-header">
      <div className="brand"><span className="brand-mark"><StackIcon size={24} aria-hidden="true" /></span>
        <h1 className="workbench-title">{showResults ? "Resultados da vetorização" : "Mesa de vetorização"}</h1>
      </div>
      <div className="button-group">
        {token && <Button variant="text" type="button" disabled={busy} onClick={() => void perform(async () => {
          try {
            await request("/v1/workspace", token, { method: "DELETE" });
          } catch (cause) {
            if (!(cause instanceof ApiError) || cause.status !== 401) throw cause;
          }
          setToken(null);
          clearDocument();
        })}>{accountAction ? "Limpar área de trabalho" : "Encerrar sessão"}</Button>}
        {accountAction}
      </div>
    </header>
    <main id="workspace" tabIndex={-1} aria-label={showResults ? "Resultados da vetorização" : undefined}>
      <ProcessingDialog job={job} open={Boolean(job) && !hasApproved && !modalMinimized} busy={busy} error={modalError}
        rasterInput={document?.source_format !== "pdf"} pollError={polling ? pollError : ""}
        retry={() => { setModalError(""); retryPolling(); }} cancel={cancelProcessing} back={() => removeResult(true)}
        minimize={() => setModalMinimized(true)} afterClose={() => {
          if (showResume) resumeDialog.current?.focus();
          else if (!showResults) showSection(documentHeading.current);
        }} />
      <WorkflowProgress step={step} hint={stepHint} />
      {error && <Alert className="workspace-error" severity="error" variant="outlined">{error}</Alert>}
      {!document ? <UploadPanel inputRef={fileInput} onChoose={upload} disabled={!ready || busy} busy={uploading} /> : !showResults ? <>
        <div className="document-bar">
          <div className="document-identity">
            <span className="document-icon"><SourceIcon size={24} aria-hidden="true" /></span>
            <div className="document-meta">
              <h2 className="document-name" ref={documentHeading} tabIndex={-1} title={filename}>{filename}</h2>
              <p className="caption-2">{document.candidate_count} candidatas detectadas · {enabledCount} selecionadas{pendingChanges ? " · Ajustes por salvar" : ""}</p>
              {tooManyRegions && <p className="limit-message caption-2" role="status">Selecione até {MAX_JOB_REGIONS} regiões por processamento.</p>}
            </div>
          </div>
          <div className="button-group">
            {showResume && <Button type="button" variant="contained" ref={resumeDialog}
              onClick={() => setModalMinimized(false)}>Ver processamento</Button>}
            {hasApproved && <Button type="button" variant="contained" disabled={busy} onClick={() => {
              setResultsLocation(true);
              setResultsRequested(true);
            }}>Ver resultados</Button>}
            <Button type="button" variant="text" disabled={busy} onClick={() => void perform(async () => {
              await request(`/v1/documents/${document.id}`, token ?? undefined, { method: "DELETE" });
              clearDocument();
            })}><FileXIcon size={16} aria-hidden="true" /> Descartar arquivo</Button>
            <Button type="button" variant="outlined" disabled={busy || polling || !pendingChanges} onClick={() => void perform(async () => { await saveSelection(); })}>Salvar seleção</Button>
            <Button ref={processButton} type="button" variant="contained" disabled={busy || !!job || !enabledCount || tooManyRegions} onClick={start}><PlayIcon size={16} aria-hidden="true" /> Processar seleção</Button>
          </div>
        </div>
        {page && <div className="workspace-grid">
          <SourcePanel key={page.index} page={page} src={preview.url} error={preview.error} regions={regions.visible} active={regions.active}
            select={regions.setActive} original={original} setOriginal={setOriginal} busy={busy || polling} applyCrop={regions.applyCrop} />
          <div className="workspace-inspector">
            <RegionsPanel pages={document.pages} page={page} regions={regions.visible} active={regions.active} checked={regions.marked} busy={busy || polling}
              mergeBlocked={regions.mergeBlocked} choosePage={regions.choosePage} select={regions.setActive}
              enable={regions.enable} toggleMerge={regions.toggleMerge} merge={regions.merge}
              sharedBackground={regions.sharedBackground} changeAllBackgrounds={regions.changeAllBackgrounds} />
            <AdjustmentPanel region={regions.selected} number={regions.visible.findIndex((region) => region.id === regions.active) + 1}
              busy={busy || polling} adjust={regions.adjust} split={regions.split}
              values={regions.values} pendingBounds={regions.pendingBounds} editBound={regions.editBound}
              confirmCrop={canConfirmCrop ? () => {
                regions.confirmCrop();
                requestAnimationFrame(() => processButton.current?.focus());
              } : undefined}
              background={regions.changeBackground} useWholeImage={canUseWholeImage
                ? () => regions.applyCrop([0, 0, 1, 1]) : undefined} />
          </div>
        </div>}
      </> : <>
        <Button type="button" variant="outlined" disabled={busy} onClick={() => {
          setResultsLocation(false);
          setResultsRequested(false);
        }}>
          <ArrowLeftIcon size={16} aria-hidden="true" /> Voltar aos ajustes
        </Button>
        {job && snapshot &&
          <ResultsPanel headingRef={resultsHeading} job={job} selection={snapshot} mark={picked?.region_id} busy={busy}
            selectionChanged={pendingChanges || regions.savedRevision !== snapshot.revision}
            compare={(result) => setInspection({ result, destination: "compare" })}
            exportSized={(result) => setInspection({ result, destination: "export" })} download={download}
            downloadSvg={downloadSvg} outlines={outlines}
            setOutline={(path, outline) => {
              setOutlineError(null);
              setOutlines((current) => new Map(current).set(path, outline));
            }}
            outlineError={outlineError} outlineLoading={pickedOutline !== "none" && !svg.url && !svg.error ? svgPath : null}
            clear={() => removeResult()} />}
        {compared && comparedPage && <AssetComparison headingRef={comparisonHeading} printHeadingRef={printHeading}
          region={compared} page={comparedPage} source={preview.url}
          sourceError={preview.error} svg={svg.url} error={svg.error} surface={surface} setSurface={setSurface}
          outline={pickedOutline} outlineRatio={svg.ratio} retrySvg={svg.retry}
          exportBox={picked?.outcome.asset?.view_box}
          frameClipped={picked?.outcome.asset?.provenance.some(({ key, value }) => key === "export.frame_contour" && value === true) ?? false}
          downloadPng={downloadPng} downloadPrint={downloadPrint} busy={busy} />}
      </>}
    </main>
  </div>;
}
