"use client";

import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import { ScissorsIcon } from "@phosphor-icons/react/ssr";
import { useEffect, useRef, useState } from "react";
import type { CSSProperties, PointerEvent } from "react";
import { apiBaseUrl } from "../../../lib/api/client";
import type { Box, PageViewV2, RegionV2 } from "../../../lib/api/types";

function boxStyle(raw: number[]): CSSProperties {
  const [left = 0, top = 0, right = 1, bottom = 1] = raw;
  return {
    left: `${left * 100}%`,
    top: `${top * 100}%`,
    width: `${(right - left) * 100}%`,
    height: `${(bottom - top) * 100}%`,
  };
}

type Point = [x: number, y: number];

function point(event: PointerEvent<HTMLDivElement>): Point {
  const rect = event.currentTarget.getBoundingClientRect();
  const clamp = (value: number) => Math.min(1, Math.max(0, value));
  return [clamp((event.clientX - rect.left) / rect.width), clamp((event.clientY - rect.top) / rect.height)];
}

function cropBox([x, y]: Point, [endX, endY]: Point): Box {
  return [Math.min(x, endX), Math.min(y, endY), Math.max(x, endX), Math.max(y, endY)];
}

export function resolveApiMediaUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  if (url.startsWith("http") || url.startsWith("blob:") || url.startsWith("data:")) return url;
  return `${apiBaseUrl()}${url}`;
}

export function PageCanvas({
  page,
  regions,
  active,
  select,
  original,
  setOriginal,
  busy,
  applyCrop,
}: {
  page: PageViewV2;
  regions: RegionV2[];
  active?: string;
  select: (id: string) => void;
  original: boolean;
  setOriginal: (value: boolean) => void;
  busy: boolean;
  applyCrop: (bbox: Box) => boolean;
}) {
  const [drawingFor, setDrawingFor] = useState<string>();
  const [draft, setDraft] = useState<Box>();
  const [drawingError, setDrawingError] = useState("");
  const pointer = useRef<{ id: number; start: Point } | null>(null);
  const drawing = Boolean(drawingFor && drawingFor === active && !busy);
  const framed = page.detection.instances.some((item) => item.method?.name === "preview_raster_frame");
  const src = resolveApiMediaUrl(page.preview_url);

  useEffect(() => {
    if (drawingFor && (drawingFor !== active || busy)) {
      pointer.current = null;
      setDrawingFor(undefined);
      setDraft(undefined);
      setDrawingError("");
    }
  }, [active, busy, drawingFor]);

  function stopDrawing() {
    pointer.current = null;
    setDrawingFor(undefined);
    setDraft(undefined);
    setDrawingError("");
  }

  return (
    <Paper component="section" className="panel canvas-panel" aria-label="Prévia do documento">
      <div className="panel-head">
        <div>
          <h2 className="title-3">Página {page.index + 1}</h2>
          <p className="caption-2">
            {framed ? "Moldura externa detectada" : `${page.detection.instances.length} candidatas detectadas`}
          </p>
        </div>
        <div className="button-group">
          {active && src ? (
            <Button
              type="button"
              variant="outlined"
              disabled={busy}
              onClick={() => {
                stopDrawing();
                if (!drawing) setDrawingFor(active);
              }}
            >
              <ScissorsIcon size={16} aria-hidden="true" />
              {drawing ? "Cancelar desenho" : "Desenhar recorte"}
            </Button>
          ) : null}
          <label className="inline-control caption-1">
            <input type="checkbox" checked={original} onChange={(event) => setOriginal(event.target.checked)} />
            Contornos originais
          </label>
        </div>
      </div>

      <div className="canvas-space" data-drawing={drawing}>
        {src ? (
          <div className="artboard" style={{ maxWidth: `${(36 * page.width) / page.height}rem` }}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={src}
              alt={`Prévia da página ${page.index + 1}`}
              width={page.width}
              height={page.height}
              draggable={false}
            />
            {original
              ? page.detection.instances.map((item) => (
                  <span className="original-box" key={item.id} style={boxStyle(item.bbox)} aria-hidden="true" />
                ))
              : null}
            {regions.map((region, index) => (
              <button
                type="button"
                className="region-box"
                key={region.id}
                data-enabled={region.enabled}
                data-active={region.id === active}
                onClick={() => select(region.id)}
                aria-label={`Selecionar região ${index + 1} na prévia`}
                aria-pressed={active === region.id}
                style={boxStyle(region.bbox)}
              >
                <span aria-hidden="true">{index + 1}</span>
              </button>
            ))}
            {drawing ? (
              <div
                className="crop-drawing"
                aria-hidden="true"
                onPointerDown={(event) => {
                  if (pointer.current || event.button !== 0) return;
                  const start = point(event);
                  pointer.current = { id: event.pointerId, start };
                  event.currentTarget.setPointerCapture(event.pointerId);
                  setDrawingError("");
                  setDraft(cropBox(start, start));
                }}
                onPointerMove={(event) => {
                  if (pointer.current?.id === event.pointerId) {
                    setDraft(cropBox(pointer.current.start, point(event)));
                  }
                }}
                onPointerUp={(event) => {
                  if (pointer.current?.id !== event.pointerId) return;
                  const bbox = cropBox(pointer.current.start, point(event));
                  pointer.current = null;
                  setDraft(undefined);
                  const rect = event.currentTarget.getBoundingClientRect();
                  if ((bbox[2] - bbox[0]) * rect.width < 4 || (bbox[3] - bbox[1]) * rect.height < 4) {
                    setDrawingError("Arraste para desenhar um recorte maior.");
                    return;
                  }
                  if (applyCrop(bbox)) stopDrawing();
                  else setDrawingError("Desenhe uma área que inclua parte da região selecionada.");
                }}
                onLostPointerCapture={(event) => {
                  if (pointer.current?.id !== event.pointerId) return;
                  pointer.current = null;
                  setDraft(undefined);
                }}
              >
                {draft ? <span className="crop-outline" style={boxStyle(draft)} /> : null}
              </div>
            ) : null}
          </div>
        ) : (
          <p className="caption-2">Prévia indisponível.</p>
        )}
      </div>

      {drawing ? (
        <p className="crop-hint caption-2" role={drawingError ? "alert" : "status"}>
          {drawingError || "Arraste de um canto ao outro para marcar a área. O recorte será selecionado para processar."}
        </p>
      ) : null}

      <div className="canvas-foot caption-4">
        <span className="legend">
          <i aria-hidden="true" /> Região de trabalho
        </span>
        {original ? (
          <span className="legend original">
            <i aria-hidden="true" /> Detecção original
          </span>
        ) : null}
      </div>
    </Paper>
  );
}
