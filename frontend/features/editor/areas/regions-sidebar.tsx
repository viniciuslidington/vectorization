"use client";

import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import { CheckIcon, CornersOutIcon, ArrowsHorizontalIcon, ArrowsVerticalIcon, StackPlusIcon } from "@phosphor-icons/react/ssr";
import { useId } from "react";
import type { Background, PageViewV2, RegionV2 } from "../../../lib/api/types";
import { statusText } from "../panels/labels";

const SIMPLE_BG_OPTIONS: [Background, string][] = [
  ["preserve", "Manter fundo"],
  ["transparent", "Fundo transparente"],
];

const ADVANCED_BG_OPTIONS: [Background, string][] = [
  ["preserve", "Manter fundo"],
  ["transparent", "Fundo transparente"],
  ["needs_review", "Revisar fundo"],
];

const BOUND_LABELS = ["Esquerda", "Topo", "Direita", "Inferior"] as const;

export function RegionsSidebar({
  pages,
  page,
  regions,
  active,
  selected,
  selectedNumber,
  marked,
  busy,
  isAdvanced,
  mergeBlocked,
  sharedBackground,
  values,
  pendingBounds,
  canConfirmCrop,
  canUseWholeImage,
  choosePage,
  select,
  enable,
  toggleMerge,
  merge,
  changeAllBackgrounds,
  changeBackground,
  editBound,
  adjust,
  split,
  confirmCrop,
  useWholeImage,
}: {
  pages: PageViewV2[];
  page: PageViewV2;
  regions: RegionV2[];
  active?: string;
  selected?: RegionV2;
  selectedNumber: number;
  marked: Set<string>;
  busy: boolean;
  isAdvanced: boolean;
  mergeBlocked: boolean;
  sharedBackground?: Background;
  values: string[];
  pendingBounds: boolean;
  canConfirmCrop: boolean;
  canUseWholeImage: boolean;
  choosePage: (index: number) => void;
  select: (id: string) => void;
  enable: (id: string, enabled: boolean) => void;
  toggleMerge: (id: string, checked: boolean) => void;
  merge: () => void;
  changeAllBackgrounds: (background: Background) => void;
  changeBackground: (background: Background) => void;
  editBound: (index: number, value: string) => void;
  adjust: () => void;
  split: (direction: "horizontal" | "vertical") => void;
  confirmCrop?: () => void;
  useWholeImage?: () => void;
}) {
  const pageSelectId = useId();
  const generalBgId = useId();
  const regionBgId = useId();

  const bgOptions = isAdvanced ? ADVANCED_BG_OPTIONS : SIMPLE_BG_OPTIONS;
  const originStatus = selected
    ? page.detection.instances.find((origin) => origin.id === selected.origin_ids[0])?.status
    : undefined;

  return (
    <div className="workspace-inspector">
      <Paper component="aside" className="panel" aria-label="Regiões da página">
        <div className="panel-head">
          <div>
            <h2 className="title-3">Regiões</h2>
            <p className="caption-2">{regions.length} nesta página</p>
          </div>
          {isAdvanced ? (
            <Button
              type="button"
              variant="outlined"
              size="small"
              disabled={busy || marked.size < 2 || mergeBlocked}
              onClick={merge}
            >
              <StackPlusIcon size={15} aria-hidden="true" />
              Mesclar ({marked.size})
            </Button>
          ) : null}
        </div>

        <div className="field-row">
          {pages.length > 1 ? (
            <label className="field" htmlFor={pageSelectId}>
              <span className="field-label">Página</span>
              <select
                id={pageSelectId}
                className="field-select"
                value={page.index}
                disabled={busy}
                onChange={(event) => choosePage(Number(event.target.value))}
              >
                {pages.map((item) => (
                  <option key={item.index} value={item.index}>
                    Página {item.index + 1}
                  </option>
                ))}
              </select>
            </label>
          ) : null}

          <label className="field" htmlFor={generalBgId}>
            <span className="field-label">Fundo geral</span>
            <select
              id={generalBgId}
              className="field-select"
              value={sharedBackground ?? ""}
              disabled={busy || regions.length === 0}
              onChange={(event) => {
                if (event.target.value) changeAllBackgrounds(event.target.value as Background);
              }}
            >
              {!sharedBackground ? <option value="">Fundos personalizados</option> : null}
              {SIMPLE_BG_OPTIONS.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        </div>

        {regions.length === 0 ? (
          <p className="caption-2">Nenhuma região nesta página.</p>
        ) : (
          <ul className="region-list">
            {regions.map((region, index) => {
              const isActive = region.id === active;
              return (
                <li key={region.id} className="region-item" data-active={isActive}>
                  <div className="region-main">
                    <input
                      type="checkbox"
                      aria-label={`Processar região ${index + 1}`}
                      checked={region.enabled}
                      disabled={busy}
                      onChange={(event) => enable(region.id, event.target.checked)}
                    />
                    <button
                      type="button"
                      className="region-select"
                      aria-pressed={isActive}
                      onClick={() => select(region.id)}
                    >
                      <span className="title-4">Região {index + 1}</span>
                      <span className="caption-5">
                        {region.background === "transparent"
                          ? "Fundo transparente"
                          : region.background === "needs_review"
                            ? "Revisar fundo"
                            : "Manter fundo"}
                      </span>
                    </button>
                    {isAdvanced ? (
                      <label className="merge-check caption-5">
                        <input
                          type="checkbox"
                          aria-label={`Marcar região ${index + 1} para mesclar`}
                          checked={marked.has(region.id)}
                          disabled={busy}
                          onChange={(event) => toggleMerge(region.id, event.target.checked)}
                        />
                        Mesclar
                      </label>
                    ) : null}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </Paper>

      <Paper component="aside" className="panel" aria-label="Ajuste da região">
        <div className="panel-head">
          <div>
            <h2 className="title-3">{selected ? `Região ${selectedNumber}` : "Ajuste da região"}</h2>
            {selected && originStatus ? (
              <p className="caption-2">Detecção: {statusText(originStatus)}</p>
            ) : null}
          </div>
        </div>

        {!selected ? (
          <p className="caption-2">Selecione uma região na lista ou na prévia para ajustar.</p>
        ) : (
          <div style={{ display: "grid", gap: "0.9rem" }}>
            <label className="field" htmlFor={regionBgId}>
              <span className="field-label">Fundo da região</span>
              <select
                id={regionBgId}
                className="field-select"
                value={selected.background}
                disabled={busy}
                onChange={(event) => changeBackground(event.target.value as Background)}
              >
                {bgOptions.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>

            {canConfirmCrop && confirmCrop ? (
              <Button type="button" variant="contained" size="small" disabled={busy} onClick={confirmCrop}>
                <CheckIcon size={15} aria-hidden="true" />
                Confirmar recorte
              </Button>
            ) : null}

            {canUseWholeImage && useWholeImage ? (
              <Button type="button" variant="outlined" size="small" disabled={busy} onClick={useWholeImage}>
                <CornersOutIcon size={15} aria-hidden="true" />
                Usar imagem inteira
              </Button>
            ) : null}

            {isAdvanced ? (
              <>
                <div className="button-group">
                  <Button
                    type="button"
                    variant="outlined"
                    size="small"
                    disabled={busy || pendingBounds}
                    onClick={() => split("vertical")}
                  >
                    <ArrowsHorizontalIcon size={15} aria-hidden="true" />
                    Dividir vertical
                  </Button>
                  <Button
                    type="button"
                    variant="outlined"
                    size="small"
                    disabled={busy || pendingBounds}
                    onClick={() => split("horizontal")}
                  >
                    <ArrowsVerticalIcon size={15} aria-hidden="true" />
                    Dividir horizontal
                  </Button>
                </div>

                <div className="bounds-grid">
                  {BOUND_LABELS.map((label, index) => (
                    <label key={label} className="field">
                      <span className="field-label">{label} (%)</span>
                      <input
                        type="number"
                        className="field-input tabular-nums"
                        aria-label={label}
                        min={0}
                        max={100}
                        step="any"
                        value={values[index] ?? ""}
                        disabled={busy}
                        onChange={(event) => editBound(index, event.target.value)}
                      />
                    </label>
                  ))}
                </div>

                {pendingBounds ? (
                  <div style={{ display: "grid", gap: "0.5rem" }}>
                    <p className="caption-2" role="status">
                      Os limites serão aplicados ao salvar ou processar.
                    </p>
                    <Button type="button" variant="outlined" size="small" disabled={busy} onClick={adjust}>
                      Aplicar limites
                    </Button>
                  </div>
                ) : null}
              </>
            ) : null}
          </div>
        )}
      </Paper>
    </div>
  );
}
