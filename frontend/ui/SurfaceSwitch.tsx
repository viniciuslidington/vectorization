"use client";

import { uiCopy } from "../content/ui.pt-BR";

export type LogoSurface = "checker" | "light" | "dark";

const SURFACES = ["checker", "light", "dark"] as const;

export function SurfaceSwitch({
  value,
  onChange,
}: {
  value: LogoSurface;
  onChange: (surface: LogoSurface) => void;
}) {
  return (
    <div className="ui-surface-switch" role="group" aria-label={uiCopy.logoTile.surfaceGroupLabel}>
      {SURFACES.map((option) => (
        <button
          key={option}
          type="button"
          data-swatch={option}
          title={uiCopy.logoTile.surfaces[option]}
          aria-label={uiCopy.logoTile.surfaces[option]}
          aria-pressed={value === option}
          onClick={() => onChange(option)}
        />
      ))}
    </div>
  );
}
