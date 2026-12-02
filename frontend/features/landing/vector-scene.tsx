"use client";

import {
  ArrowUpRightIcon, BoundingBoxIcon, FilePdfIcon, FlowerIcon, MountainsIcon, SunIcon, WindIcon,
} from "@phosphor-icons/react/ssr";
import { useState } from "react";
import type { PointerEvent } from "react";
import "./vector-scene.css";

const marks = [
  { name: "Norte", Icon: MountainsIcon, tone: "violet" },
  { name: "Órbita", Icon: SunIcon, tone: "peach" },
  { name: "Flora", Icon: FlowerIcon, tone: "lime" },
  { name: "Vento", Icon: WindIcon, tone: "blue" },
] as const;

function tilt(event: PointerEvent<HTMLDivElement>) {
  if (event.pointerType !== "mouse" || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const canvas = event.currentTarget;
  const bounds = canvas.getBoundingClientRect();
  const x = (event.clientX - bounds.left) / bounds.width - 0.5;
  const y = (event.clientY - bounds.top) / bounds.height - 0.5;
  canvas.style.setProperty("--tilt-x", `${-y * 14}deg`);
  canvas.style.setProperty("--tilt-y", `${x * 18}deg`);
}

export function VectorScene() {
  const [separated, setSeparated] = useState(true);

  return <figure className="vector-scene" data-separated={separated} aria-label="Demonstração em 3D da separação de logomarcas">
    <div className="vector-scene-header">
      <span className="vector-scene-file caption-1"><FilePdfIcon size={18} aria-hidden="true" /> marcas.pdf</span>
      <span className="vector-scene-label caption-4">Exemplo interativo</span>
    </div>

    <div className="vector-scene-canvas" aria-hidden="true" onPointerMove={tilt} onPointerLeave={(event) => {
      event.currentTarget.style.removeProperty("--tilt-x");
      event.currentTarget.style.removeProperty("--tilt-y");
    }}>
      <div className="vector-scene-world">
        <div className="vector-scene-grid" />
        <div className="vector-document">
          <div className="vector-document-guide" />
          <div className="vector-document-guide" />
          <div className="vector-document-guide" />
          <div className="vector-document-guide" />
        </div>
        {marks.map(({ name, Icon, tone }) => <div className="vector-tile" data-tone={tone} key={name}>
          <div className="vector-tile-face">
            <Icon weight="duotone" />
            <span className="caption-5">{separated ? `${name}.svg` : name}</span>
          </div>
        </div>)}
      </div>
    </div>

    <figcaption className="vector-scene-footer">
      <span className="vector-scene-output caption-1" role="status">
        {separated ? <ArrowUpRightIcon size={18} aria-hidden="true" /> : <BoundingBoxIcon size={18} aria-hidden="true" />}
        {separated ? "4 SVGs individuais" : "4 regiões no PDF"}
      </span>
      <button className="vector-scene-toggle caption-1" type="button" aria-pressed={separated} onClick={() => setSeparated((current) => !current)}>
        <span className="vector-scene-switch" aria-hidden="true" /> Separar logos
      </button>
    </figcaption>
  </figure>;
}
