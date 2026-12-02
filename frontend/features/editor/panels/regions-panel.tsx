import Select from "@mui/material/Select";
import Paper from "@mui/material/Paper";
import Button from "@mui/material/Button";
import { GitMergeIcon } from "@phosphor-icons/react/ssr";
import type { Background, PageView, Region } from "../../../lib/api";
import { backgroundOptions, routeText, statusText } from "./labels";

export function RegionsPanel({ pages, page, regions, active, checked, busy, mergeBlocked, choosePage, select, enable, toggleMerge, merge, sharedBackground, changeAllBackgrounds }: {
  pages: PageView[]; page: PageView; regions: Region[]; active?: string;
  checked: Set<string>; busy: boolean; mergeBlocked: boolean; choosePage: (index: number) => void;
  select: (id: string) => void; enable: (id: string, enabled: boolean) => void;
  toggleMerge: (id: string, checked: boolean) => void; merge: () => void;
  sharedBackground?: Background; changeAllBackgrounds: (background: Background) => void;
}) {
  return <Paper component="aside" className="panel regions-panel" aria-label="Regiões detectadas">
    <div className="panel-head"><h2 className="title-3">Regiões</h2><span className="count caption-4">{regions.length}</span></div>
    {pages.some((item) => item.detection.instances.length > 0) && <div className="document-background background-select">
      <label className="caption-4" htmlFor="document-background">Fundo geral</label>
      <Select native id="document-background" value={sharedBackground ?? ""} disabled={busy}
        inputProps={{ "aria-describedby": "document-background-help" }}
        onChange={(event) => changeAllBackgrounds(event.target.value as Background)}>
        <option value="" disabled>Fundos personalizados</option>
        {backgroundOptions.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </Select>
      <p id="document-background-help" className="caption-5">Aplica a todas as regiões do arquivo. Para criar exceções, use Ajuste da região.</p>
    </div>}
    {pages.length > 1 && <div className="page-control"><label className="caption-4" htmlFor="page-select">Página</label><Select native id="page-select" value={page.index} onChange={(event) => choosePage(Number(event.target.value))}>{pages.map((item) => <option key={item.index} value={item.index}>Página {item.index + 1}</option>)}</Select></div>}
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
          <p className="caption-5">{region.confirmed ? "Traçado raster · Recorte confirmado"
            : `${region.origin_ids.length > 1 ? "Região unida" : routeText(route)} · ${statusText(origin?.status ?? "needs_review")}`}</p>
          <label className="inline-control caption-4"><input type="checkbox" checked={checked.has(region.id)}
            disabled={busy} onChange={(event) => toggleMerge(region.id, event.target.checked)}
            aria-label={`Marcar região ${index + 1} para união`} /> Marcar para unir</label>
        </li>;
      })}
      {!regions.length && <li className="caption-2 empty-list">Nenhuma região nesta página.</li>}
    </ul>
    <div className="panel-actions"><Button type="button" variant="outlined" disabled={busy || mergeBlocked || checked.size < 2} onClick={merge}><GitMergeIcon aria-hidden="true" size={16} /> Unir marcadas</Button>{mergeBlocked && <p className="caption-5">Aplique os limites das regiões marcadas antes de unir.</p>}</div>
  </Paper>;
}
