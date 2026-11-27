"use client";

import { PlayIcon, StackIcon, FileXIcon } from "@phosphor-icons/react/ssr";
import { useEffect, useRef, useState } from "react";
import { ApiError, body, isActive, json, request } from "../lib/api";
import type { Background, Box, DocumentView, Job, Region, Result, Selection } from "../lib/api";
import { containsInk, cutRegion, displayPercent, isBox, mergeRegions } from "../lib/regions";
import { useAsset } from "../lib/use-asset";
import { AdjustmentPanel, AssetComparison, EmptyCanvas, RegionsPanel, ResultsPanel, SourcePanel } from "./editor-panels";

const MAX_JOB_REGIONS = 64;

function boundsValues(region: Region) {
  return region.bbox.map((value) => String(displayPercent(value)));
}

function showComparison(heading: HTMLHeadingElement | null) {
  heading?.focus({ preventScroll: true });
  heading?.scrollIntoView({ block: "start" });
}

function message(cause: unknown) {
  return cause instanceof ApiError ? cause.message : "Não foi possível comunicar com o serviço local.";
}

export function Workbench() {
  const pending = useRef<{ revision: number; key: string } | null>(null);
  const lock = useRef(false);
  const documentHeading = useRef<HTMLHeadingElement>(null);
  const comparisonHeading = useRef<HTMLHeadingElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const restoreUploadFocus = useRef(false);
  const [ready, setReady] = useState(false);
  const [token, setToken] = useState<string | null>(null);
  const [document, setDocument] = useState<DocumentView | null>(null);
  const [filename, setFilename] = useState("");
  const [regions, setRegions] = useState<Region[]>([]);
  const [pageIndex, setPageIndex] = useState(0);
  const [active, setActive] = useState<string>();
  const [marked, setMarked] = useState(new Set<string>());
  const [dirty, setDirty] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, string[]>>({});
  const [original, setOriginal] = useState(true);
  const [job, setJob] = useState<Job | null>(null);
  const [snapshot, setSnapshot] = useState<Selection | null>(null);
  const [picked, setPicked] = useState<Result | null>(null);
  const [surface, setSurface] = useState("checker");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [pollError, setPollError] = useState("");
  const [pollAttempt, setPollAttempt] = useState(0);

  const page = document?.pages.find((item) => item.index === pageIndex);
  const visible = regions.filter((region) => region.page_index === pageIndex);
  const selected = visible.find((region) => region.id === active);
  const compared = snapshot?.regions.find((region) => region.id === picked?.region_id);
  const comparedPage = document?.pages.find((item) => item.index === compared?.page_index);
  const preview = useAsset(page?.preview_url, token);
  const sharedPreview = comparedPage?.preview_url === page?.preview_url;
  const comparisonPreview = useAsset(sharedPreview ? null : comparedPage?.preview_url, token);
  const originalCrop = sharedPreview ? preview : comparisonPreview;
  const svg = useAsset(picked?.asset_url, token);
  const jobId = job?.id;
  const polling = isActive(job?.status);
  const documentId = document?.id;
  const enabledCount = regions.filter((region) => region.enabled).length;
  const tooManyRegions = enabledCount > MAX_JOB_REGIONS;
  const pendingDrafts = Object.keys(drafts).length;

  useEffect(() => setReady(true), []);

  useEffect(() => {
    if (documentId) {
      restoreUploadFocus.current = false;
      documentHeading.current?.focus();
    }
  }, [documentId]);

  useEffect(() => {
    if (!busy && !documentId && restoreUploadFocus.current) {
      restoreUploadFocus.current = false;
      fileInput.current?.focus();
    }
  }, [busy, documentId]);

  useEffect(() => {
    if (picked) showComparison(comparisonHeading.current);
  }, [picked]);

  useEffect(() => {
    if (!jobId || !polling || !token) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const next = await json<Job>(`/v1/jobs/${jobId}`, token ?? undefined, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setJob((current) => current?.id === next.id && isActive(current.status) && current.finished <= next.finished ? next : current);
        if (isActive(next.status)) timer = setTimeout(poll, 400);
      } catch (cause) {
        if (!controller.signal.aborted) setPollError(message(cause));
      }
    }
    timer = setTimeout(poll, 400);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [jobId, polling, token, pollAttempt]);

  async function perform(action: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (cause) {
      setError(message(cause));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  function upload(file: File) {
    void perform(async () => {
      restoreUploadFocus.current = true;
      const access = token ?? (await json<{ token: string }>("/v1/workspaces", undefined, { method: "POST" })).token;
      setToken(access);
      const next = await json<DocumentView>("/v1/documents", access, {
        method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file,
      });
      setDocument(next);
      setFilename(file.name);
      setRegions(next.selection.regions);
      const firstPage = next.pages[0]?.index ?? 0;
      setPageIndex(firstPage);
      setActive(next.selection.regions.find((region) => region.page_index === firstPage)?.id);
    });
  }

  function clearResult() {
    setJob(null);
    setSnapshot(null);
    setPicked(null);
    setPollError("");
  }

  function clearDocument() {
    restoreUploadFocus.current = true;
    setDocument(null);
    setDrafts({});
    setRegions([]);
    setMarked(new Set());
    setDirty(false);
    pending.current = null;
    clearResult();
  }

  function change(next: Region[]) {
    setRegions(next);
    setDirty(true);
    setError("");
  }

  function changeRegion(id: string, fields: Partial<Region>) {
    change(regions.map((region) => region.id === id ? { ...region, ...fields } : region));
  }

  function choosePage(index: number) {
    setPageIndex(index);
    setMarked(new Set());
    setActive(regions.find((region) => region.page_index === index)?.id);
  }

  function editBound(index: number, value: string) {
    if (!selected) return;
    const originalValues = boundsValues(selected);
    setDrafts((current) => {
      const next = { ...current };
      const values = [...(current[selected.id] ?? originalValues)];
      values[index] = value;
      if (values.every((bound, position) => bound === originalValues[position])) delete next[selected.id];
      else next[selected.id] = values;
      return next;
    });
  }

  function checkedBounds(region: Region): Box | undefined {
    const values = drafts[region.id];
    if (!values) return region.bbox;
    const bbox = region.bbox.map((original, index) => {
      const percent = values[index].trim() ? Number(values[index]) : NaN;
      return percent === displayPercent(original) ? original : percent / 100;
    }) as Box;
    const originPage = document?.pages.find((item) => item.index === region.page_index);
    if (isBox(bbox) && region.origin_ids.every((id) => originPage?.detection.instances.some(
      (origin) => origin.id === id && containsInk(bbox, origin.bbox),
    ))) return bbox;

    if (pageIndex !== region.page_index) choosePage(region.page_index);
    setActive(region.id);
    setError("Preencha os limites entre 0 e 100. A região precisa ter área e cruzar todas as origens associadas.");
  }

  function adjust() {
    if (!selected) return;
    const bbox = checkedBounds(selected);
    if (!bbox) return;
    changeRegion(selected.id, { bbox });
    setDrafts((current) => {
      const next = { ...current };
      delete next[selected.id];
      return next;
    });
  }

  function split(direction: "horizontal" | "vertical") {
    if (!selected || !page || drafts[selected.id]) return;
    const halves = cutRegion(selected, page, direction);
    if (halves.some((region) => !region.origin_ids.length)) {
      setError("Cada metade precisa cruzar pelo menos uma detecção de origem.");
      return;
    }
    change(regions.flatMap((region) => region.id === selected.id ? halves : [region]));
    setMarked(new Set());
    setActive(halves[0].id);
  }

  function merge() {
    const parts = visible.filter((region) => marked.has(region.id));
    if (parts.length < 2 || parts.some((region) => drafts[region.id])) return;
    const joined = mergeRegions(parts);
    change(regions.flatMap((region) => {
      if (region.id === parts[0].id) return [joined];
      return marked.has(region.id) ? [] : [region];
    }));
    setMarked(new Set());
    setActive(joined.id);
  }

  async function saveSelection() {
    if (!document || !token) return;
    if (!dirty && !pendingDrafts) return document.selection;
    const draft = [];
    for (const region of regions) {
      const bbox = checkedBounds(region);
      if (!bbox) return;
      const { page_index, origin_ids, enabled, background } = region;
      draft.push({ page_index, bbox, origin_ids, enabled, background });
    }
    const next = await json<Selection>(`/v1/documents/${document.id}/selection`, token,
      body({ expected_revision: document.selection.revision, regions: draft }, "PUT"));
    setDocument({ ...document, selection: next });
    setRegions(next.regions);
    const byDraftId = new Map(regions.map((region, index) => [region.id, next.regions[index].id]));
    setActive((current) => current ? byDraftId.get(current) : undefined);
    setMarked(new Set());
    setDirty(false);
    setDrafts({});
    return next;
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

  function download(path: string, name: string) {
    if (!token) return;
    void perform(async () => {
      const blob = await (await request(path, token)).blob();
      const url = URL.createObjectURL(blob);
      const link = window.document.createElement("a");
      link.href = url;
      link.download = name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  }

  return <>
    <a className="skip-link" href="#workspace">Ir para a mesa de trabalho</a>
    <header className="app-header">
      <div className="brand"><span className="brand-mark"><StackIcon size={24} aria-hidden="true" /></span><h1 className="title-3">Mesa de vetorização</h1></div>
      {token && <button className="text-button button-sm" type="button" disabled={busy} onClick={() => void perform(async () => {
        try {
          await request("/v1/workspace", token, { method: "DELETE" });
        } catch (cause) {
          if (!(cause instanceof ApiError) || cause.status !== 401) throw cause;
        }
        setToken(null);
        clearDocument();
      })}>Encerrar sessão</button>}
    </header>
    <main id="workspace" tabIndex={-1}>
      {error && <p className="error-banner" role="alert">{error}</p>}
      {!document ? <EmptyCanvas inputRef={fileInput} onChoose={upload} disabled={!ready || busy} busy={busy} /> : <>
        <div className="document-bar">
          <div className="document-meta"><h2 className="heading-5" ref={documentHeading} tabIndex={-1} title={filename}>{filename}</h2>
            <p className="caption-2">{document.candidate_count} candidatas detectadas · {enabledCount} selecionadas{dirty || pendingDrafts ? " · Ajustes por salvar" : ""}</p>
            {tooManyRegions && <p className="limit-message caption-2" role="status">Selecione até {MAX_JOB_REGIONS} regiões por processamento.</p>}</div>
          <div className="button-group">
            <button type="button" className="text-button button-sm" disabled={busy} onClick={() => void perform(async () => {
              await request(`/v1/documents/${document.id}`, token ?? undefined, { method: "DELETE" });
              clearDocument();
            })}><FileXIcon size={16} aria-hidden="true" /> Descartar arquivo</button>
            <button type="button" className="secondary button-sm" disabled={busy || (!dirty && !pendingDrafts)} onClick={() => void perform(async () => { await saveSelection(); })}>Salvar seleção</button>
            <button type="button" className="primary button-sm" disabled={busy || !!job || !enabledCount || tooManyRegions} onClick={start}><PlayIcon size={16} aria-hidden="true" /> Processar seleção</button>
          </div>
        </div>
        {page && <div className="workspace-grid">
          <SourcePanel page={page} src={preview.url} error={preview.error} regions={visible} active={active}
            select={setActive} original={original} setOriginal={setOriginal} />
          <RegionsPanel pages={document.pages} page={page} regions={visible} active={active} checked={marked} busy={busy}
            mergeBlocked={Array.from(marked).some((id) => Boolean(drafts[id]))}
            choosePage={choosePage} select={setActive} enable={(id, enabled) => changeRegion(id, { enabled })}
            toggleMerge={(id, checked) => setMarked((current) => {
              const next = new Set(current);
              if (checked) next.add(id);
              else next.delete(id);
              return next;
            })} merge={merge} />
          <AdjustmentPanel region={selected} busy={busy} adjust={adjust} split={split}
            values={selected ? drafts[selected.id] ?? boundsValues(selected) : []}
            pendingBounds={Boolean(selected && drafts[selected.id])} editBound={editBound}
            background={(value: Background) => selected && changeRegion(selected.id, { background: value })} />
        </div>}
        {job && snapshot && <>
          {polling && pollError && <div className="error-banner"><span role="alert">{pollError}</span>
            <button type="button" className="secondary button-sm" onClick={() => { setPollError(""); setPollAttempt((value) => value + 1); }}>Retomar consulta</button></div>}
          <ResultsPanel job={job} selection={snapshot} mark={picked?.region_id} busy={busy} choose={(item) => item === picked ? showComparison(comparisonHeading.current) : setPicked(item)} download={download}
            cancel={() => void perform(async () => {
              const next = await json<Job>(`/v1/jobs/${job.id}/cancel`, token ?? undefined, { method: "POST" });
              setJob((current) => current?.id === next.id && isActive(current.status) ? next : current);
              setPollError("");
            })}
            clear={() => void perform(async () => {
              await request(`/v1/jobs/${job.id}`, token ?? undefined, { method: "DELETE" });
              clearResult();
            })} />
        </>}
        {compared && comparedPage && <AssetComparison headingRef={comparisonHeading} region={compared} page={comparedPage} source={originalCrop.url}
          sourceError={originalCrop.error} svg={svg.url} error={svg.error} surface={surface} setSurface={setSurface} />}
      </>}
    </main>
  </>;
}
