"use client";

import { FilePdfIcon, FlowerIcon, MountainsIcon, SunIcon, WindIcon } from "@phosphor-icons/react/ssr";
import { useState } from "react";
import { landingCopy } from "../../content/landing.pt-BR";
import "./vector-scene.css";

const marks = [
  { name: "Norte", Icon: MountainsIcon, tone: "violet" },
  { name: "Órbita", Icon: SunIcon, tone: "peach" },
  { name: "Flora", Icon: FlowerIcon, tone: "lime" },
  { name: "Vento", Icon: WindIcon, tone: "blue" },
] as const;

export function VectorScene() {
  const [separated, setSeparated] = useState(true);

  return (
    <figure className="vector-scene" data-separated={separated} aria-label={landingCopy.vectorScene.ariaLabel}>
      <div className="vector-scene-header">
        <span className="vector-scene-file">
          <FilePdfIcon size={18} aria-hidden="true" /> {landingCopy.vectorScene.filename}
        </span>
        <span className="vector-scene-meta">{landingCopy.vectorScene.badge}</span>
      </div>

      <div className="vector-scene-canvas" aria-hidden="true">
        <div className="vector-document">
          {marks.map(({ name, Icon, tone }, index) => (
            <div className="vector-region" key={name}>
              <span className="vector-region-index">{index + 1}</span>
              <div className="vector-tile" data-tone={tone}>
                <Icon weight="duotone" />
                <span>{separated ? `${name}.svg` : name}</span>
              </div>
            </div>
          ))}
        </div>
      </div>

      <figcaption className="vector-scene-footer">
        <span className="vector-scene-meta" role="status">
          {separated ? landingCopy.vectorScene.separatedStatus : landingCopy.vectorScene.groupedStatus}
        </span>
        <button
          className="vector-scene-toggle caption-1"
          type="button"
          aria-pressed={separated}
          onClick={() => setSeparated((current) => !current)}
        >
          <span className="vector-scene-switch" aria-hidden="true" /> {landingCopy.vectorScene.toggleLabel}
        </button>
      </figcaption>
    </figure>
  );
}
