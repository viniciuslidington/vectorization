import { CornersInIcon, DownloadSimpleIcon, FileImageIcon, GitMergeIcon, ScissorsIcon } from "@phosphor-icons/react/ssr";
import type { CSSProperties, RefObject } from "react";
import type { Background, Box, Job, PageView, Region, Result, Selection } from "../lib/api";
import { isActive } from "../lib/api";

const states: Record<string, string> = {
  detected: "Detectada", needs_review: "Em revisão", approved: "Aprovado",
  failed: "Falhou", queued: "Na fila", running: "Processando", completed: "Concluído",
  partial: "Resultado parcial", cancelled: "Cancelado", not_processed: "Pendente",
};
export const statusText = (status: string) => states[status] ?? status;
const strategies: Record<string, string> = {
  native_extraction: "Vetor nativo", raster_tracing: "Traçado raster", hybrid: "Composição híbrida", needs_review: "Estratégia em revisão",
};
export const routeText = (route?: string) => route ? strategies[route] ?? route : "Estratégia em revisão";

function boxStyle([left, top, right, bottom]: Box): CSSProperties {
  return { left: `${left * 100}%`, top: `${top * 100}%`, width: `${(right - left) * 100}%`, height: `${(bottom - top) * 100}%` };
}

function PreviewLoading({ children }: { children: string }) {
  return <>
    <span className="preview-placeholder" aria-hidden="true" />
    <p role="status" className="caption-2">{children}</p>
  </>;
}

export function SourcePanel({ page, src, error, regions, active, select, original, setOriginal }: {
  page: PageView;
  src: string | null;
  error: string | null;
  regions: Region[];
  active?: string;
  select: (id: string) => void;
  original: boolean;
  setOriginal: (value: boolean) => void;
}) {
  return <section className="panel canvas-panel" aria-label="Prévia do documento">
    <div className="panel-head">
      <div><h2 className="title-3">Página {page.index + 1}</h2><p className="caption-2">{page.detection.instances.length} candidatas detectadas</p></div>
      <label className="inline-control caption-1"><input type="checkbox" checked={original} onChange={(event) => setOriginal(event.target.checked)} /> Contornos originais</label>
    </div>
    <div className="canvas-space">
      {src ? <div className="artboard" style={{ maxWidth: `${36 * page.width / page.height}rem` }}>
        {/* The authenticated preview is already sized by the engine. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={src} alt={`Prévia da página ${page.index + 1}`} />
        {original && page.detection.instances.map((item) => <span className="original-box" key={item.id} style={boxStyle(item.bbox)} aria-hidden="true" />)}
        {regions.map((region, index) => <button type="button" className="region-box"
          key={region.id} data-enabled={region.enabled} data-active={region.id === active}
          onClick={() => select(region.id)} aria-label={`Selecionar região ${index + 1} na prévia`}
          aria-pressed={active === region.id} style={boxStyle(region.bbox)}>
          <span aria-hidden="true">{index + 1}</span>
        </button>)}
      </div> : error ? <p role="alert" className="caption-2">{error}</p>
        : page.preview_url ? <div className="canvas-placeholder"><PreviewLoading>Carregando prévia…</PreviewLoading></div>
        : <p className="caption-2">Prévia indisponível.</p>}
    </div>
    <div className="canvas-foot caption-4"><span className="legend"><i /> Região de trabalho</span><span className="legend original"><i /> Detecção original</span></div>
  </section>;
}

export function RegionsPanel({ pages, page, regions, active, checked, busy, mergeBlocked, choosePage, select, enable, toggleMerge, merge }: {
  pages: PageView[]; page: PageView; regions: Region[]; active?: string;
  checked: Set<string>; busy: boolean; mergeBlocked: boolean; choosePage: (index: number) => void;
  select: (id: string) => void; enable: (id: string, enabled: boolean) => void;
  toggleMerge: (id: string, checked: boolean) => void; merge: () => void;
}) {
  return <aside className="panel regions-panel" aria-label="Regiões detectadas">
    <div className="panel-head"><h2 className="title-3">Regiões</h2><span className="count caption-4">{regions.length}</span></div>
    {pages.length > 1 && <div className="page-control"><label className="caption-4" htmlFor="page-select">Página</label><select id="page-select" value={page.index} onChange={(event) => choosePage(Number(event.target.value))}>{pages.map((item) => <option key={item.index} value={item.index}>Página {item.index + 1}</option>)}</select></div>}
    <ul className="regions-list">
      {regions.map((region, index) => {
        const origin = page.detection.instances.find((item) => item.id === region.origin_ids[0]);
        const route = page.strategies.find((item) => item.origin_id === origin?.id)?.route;
        return <li key={region.id} className="region-row" data-active={active === region.id}>
          <div className="region-row-top">
            <button type="button" className="region-name title-4" aria-pressed={active === region.id} onClick={() => select(region.id)}>
              <span aria-hidden="true" className="region-number caption-4">{index + 1}</span> Região {index + 1}
            </button>
            <input type="checkbox" aria-label={`Processar região ${index + 1}`} checked={region.enabled}
              disabled={busy} onChange={(event) => enable(region.id, event.target.checked)} />
          </div>
          <p className="caption-5">{region.origin_ids.length > 1 ? "Região unida" : routeText(route)} · {statusText(origin?.status ?? "needs_review")}</p>
          <label className="inline-control caption-4"><input type="checkbox" checked={checked.has(region.id)}
            disabled={busy} onChange={(event) => toggleMerge(region.id, event.target.checked)}
            aria-label={`Marcar região ${index + 1} para união`} /> Marcar para unir</label>
        </li>;
      })}
      {!regions.length && <li className="caption-2 empty-list">Nenhuma região nesta página.</li>}
    </ul>
    <div className="panel-actions"><button type="button" className="secondary button-sm" disabled={busy || mergeBlocked || checked.size < 2} onClick={merge}><GitMergeIcon aria-hidden="true" size={16} /> Unir marcadas</button>{mergeBlocked && <p className="caption-5">Aplique os limites das regiões marcadas antes de unir.</p>}</div>
  </aside>;
}

export function AdjustmentPanel({ region, busy, values, pendingBounds, editBound, adjust, split, background }: {
  region?: Region; busy: boolean; values: string[]; pendingBounds: boolean;
  editBound: (index: number, value: string) => void; adjust: () => void;
  split: (direction: "horizontal" | "vertical") => void; background: (value: Background) => void;
}) {
  return <aside className="panel adjust-panel" aria-label="Ajuste da região">
    <div className="panel-head"><h2 className="title-3">Ajuste da região</h2><CornersInIcon aria-hidden="true" size={18} /></div>
    {region ? <div className="adjust-content">
      <form onSubmit={(event) => { event.preventDefault(); adjust(); }}>
        <fieldset disabled={busy}>
          <legend className="caption-4">Limites da página (%)</legend>
          <div className="coordinates">
            {["Esquerda", "Topo", "Direita", "Base"].map((label, index) => <label key={label} className="caption-4">{label}
              <input type="number" name={`bound-${index}`} step="any" min="0" max="100" required value={values[index]} onChange={(event) => editBound(index, event.target.value)} />
            </label>)}
          </div>
          <button className="secondary button-sm" type="submit">Aplicar limites</button>
          {pendingBounds && <p className="caption-5" role="status">Os limites serão aplicados ao salvar ou processar.</p>}
        </fieldset>
      </form>
      <div className="split-actions">
        <button className="text-button button-sm" type="button" onClick={() => split("vertical")} disabled={busy || pendingBounds}><ScissorsIcon aria-hidden="true" size={16} /> Dividir em colunas</button>
        <button className="text-button button-sm" type="button" onClick={() => split("horizontal")} disabled={busy || pendingBounds}><ScissorsIcon aria-hidden="true" size={16} /> Dividir em linhas</button>
      </div>
      <label className="background-select caption-4">Fundo da região
        <select value={region.background} disabled={busy} onChange={(event) => background(event.target.value as Background)}>
          <option value="preserve">Manter fundo</option><option value="transparent">Solicitar transparência</option><option value="needs_review">Revisar fundo</option>
        </select>
      </label>
    </div> : <p className="panel-empty caption-2">Selecione uma região para ajustar os limites.</p>}
  </aside>;
}

export function ResultsPanel({ job, selection, mark, cancel, choose, download, clear, busy }: {
  job: Job; selection: Selection; mark?: string; cancel: () => void; choose: (item: Result) => void;
  download: (url: string, filename: string) => void; clear: () => void; busy: boolean;
}) {
  return <section className="panel results-panel" aria-label="Processamento">
    <div className="panel-head">
      <div><h2 className="title-3">Processamento</h2><p className="caption-2" role="status">{statusText(job.status)} · {job.finished} de {job.total} regiões</p></div>
      {isActive(job.status) ? <button type="button" className="secondary button-sm" disabled={busy} onClick={cancel}>Cancelar</button>
      : <div className="button-group">
        {job.bundle_url && <button type="button" className="primary button-sm" disabled={busy} onClick={() => download(job.bundle_url!, "logos.zip")}><DownloadSimpleIcon aria-hidden="true" size={16} /> Baixar ZIP</button>}
        <button type="button" className="secondary button-sm" disabled={busy} onClick={clear}>Remover resultado</button>
      </div>}
    </div>
    <div className="results-content">
      <progress aria-label="Regiões processadas" value={job.finished} max={job.total} />
      {job.issue && <p className="caption-2" role="alert">{job.issue.message}</p>}
      {job.regions.length > 0 && <ul>
        {job.regions.map((item, index) => {
          const issue = item.outcome.issues[0] ?? item.outcome.report?.critical_failures[0] ?? item.outcome.report?.issues[0];
          const region = selection.regions.find((region) => region.id === item.region_id);
          const regionNumber = region && selection.regions.filter((item) => item.page_index === region.page_index)
            .findIndex((item) => item.id === region.id) + 1;
          return <li key={item.region_id}><div><span className="title-4">{region ? `Região ${regionNumber} · Página ${region.page_index + 1}` : `Resultado ${index + 1}`}</span><p className="caption-2">{statusText(item.outcome.status)}{issue ? ` · ${issue.message}` : ""}</p></div>
            {item.asset_url && <div className="button-group">
              <button type="button" className="secondary button-sm" aria-pressed={mark === item.region_id} onClick={() => choose(item)}>Comparar</button>
              <button type="button" className="secondary button-sm" disabled={busy} onClick={() => download(item.asset_url!, `logo-${index + 1}.svg`)}>Baixar SVG</button>
            </div>}
          </li>;
        })}
      </ul>}
    </div>
  </section>;
}

export function AssetComparison({ headingRef, region, page, source, sourceError, svg, error, surface, setSurface }: {
  headingRef: RefObject<HTMLHeadingElement | null>; region: Region; page: PageView; source: string | null; sourceError: string | null; svg: string | null; error: string | null;
  surface: string; setSurface: (value: string) => void;
}) {
  const [left, top, right, bottom] = region.bbox;
  const width = right - left;
  const height = bottom - top;
  const ratio = (page.width * width) / (page.height * height);
  const frame = { aspectRatio: ratio, width: `min(100%, ${24 * ratio}rem)` };
  return <section className="panel results-panel" aria-label="Comparação do SVG aprovado">
    <div className="panel-head"><h2 className="title-3" ref={headingRef} tabIndex={-1}>Comparação visual</h2>
      <label className="inline-control caption-4">Fundo da prévia <select value={surface} onChange={(event) => setSurface(event.target.value)}>
        <option value="checker">Quadriculado</option><option value="light">Claro</option><option value="dark">Escuro</option>
      </select></label></div>
    <div className="compare-grid">
      <figure><figcaption className="caption-1">Região original</figcaption><div className="asset-frame crop" data-surface={surface} style={frame}>
        {source ? <img alt="Região original do documento" src={source} style={{ width: `${100 / width}%`, height: `${100 / height}%`, left: `${-left * 100 / width}%`, top: `${-top * 100 / height}%` }} /> : sourceError ? <p role="alert" className="caption-2">{sourceError}</p> : <PreviewLoading>Carregando região…</PreviewLoading>}
      </div></figure>
      <figure><figcaption className="caption-1">SVG aprovado</figcaption><div className="asset-frame" data-surface={surface} style={frame}>
        {svg ? <img alt="SVG aprovado" src={svg} /> : error ? <p role="alert" className="caption-2">{error}</p> : <PreviewLoading>Carregando SVG…</PreviewLoading>}
      </div></figure>
    </div>
  </section>;
}

export function EmptyCanvas({ inputRef, onChoose, disabled, busy }: { inputRef: RefObject<HTMLInputElement | null>; onChoose: (file: File) => void; disabled: boolean; busy: boolean }) {
  return <section className="empty-canvas" aria-label="Enviar documento">
    <div className="empty-card">
      <span className="upload-icon"><FileImageIcon aria-hidden="true" size={32} weight="light" /></span>
      <h2 className="heading-5">Abra um arquivo para começar</h2>
      <p className="body-3">PDF, PNG, JPEG ou WebP</p>
      <label className="primary button-md file-picker" data-disabled={disabled}>
        <span>{busy ? "Inspecionando…" : "Escolher arquivo"}</span>
        <input ref={inputRef} type="file" accept=".pdf,.png,.jpg,.jpeg,.webp" disabled={disabled} onChange={(event) => {
          const file = event.currentTarget.files?.[0];
          event.currentTarget.value = "";
          if (file) onChoose(file);
        }} />
      </label>
    </div>
  </section>;
}
