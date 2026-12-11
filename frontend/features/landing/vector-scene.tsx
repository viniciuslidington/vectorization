"use client";

import { FilePdfIcon, FlowerIcon, MountainsIcon, SunIcon, WindIcon } from "@phosphor-icons/react/ssr";
import { useState } from "react";
import "./vector-scene.css";

const marks = [
  { name: "Norte", Icon: MountainsIcon, tone: "violet" },
  { name: "Órbita", Icon: SunIcon, tone: "peach" },
  { name: "Flora", Icon: FlowerIcon, tone: "lime" },
  { name: "Vento", Icon: WindIcon, tone: "blue" },
] as const;

export function VectorScene() {
  const [separated, setSeparated] = useState(true);

  return <figure className="vector-scene" data-separated={separated} aria-label="Demonstração da separação de logomarcas">
    <div className="vector-scene-header">
      <span className="vector-scene-file"><FilePdfIcon size={18} aria-hidden="true" /> marcas.pdf</span>
      <span className="vector-scene-meta">Exemplo interativo</span>
    </div>

    <div className="vector-scene-canvas" aria-hidden="true">
      <div className="vector-document">
        {marks.map(({ name, Icon, tone }, index) => <div className="vector-region" key={name}>
          <span className="vector-region-index">{index + 1}</span>
          <div className="vector-tile" data-tone={tone}>
            <Icon weight="duotone" />
            <span>{separated ? `${name}.svg` : name}</span>
          </div>
        </div>)}
      </div>
    </div>

    <figcaption className="vector-scene-footer">
      <span className="vector-scene-meta" role="status">
        {separated ? "4 SVGs individuais" : "4 regiões no PDF"}
      </span>
      <button className="vector-scene-toggle caption-1" type="button" aria-pressed={separated} onClick={() => setSeparated((current) => !current)}>
        <span className="vector-scene-switch" aria-hidden="true" /> Separar logos
      </button>
    </figcaption>
  </figure>;
}
