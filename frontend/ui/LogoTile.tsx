"use client";

import Button from "@mui/material/Button";
import { DownloadSimpleIcon } from "@phosphor-icons/react/ssr";
import { useState } from "react";
import { uiCopy } from "../content/ui.pt-BR";
import { StatusBadge } from "./StatusBadge";
import type { ProductStatus } from "./StatusBadge";

export type LogoSurface = "checker" | "light" | "dark";

export function LogoTile({
  name,
  previewUrl,
  status = "approved",
  subtitle,
  defaultSurface = "checker",
  onExport,
}: {
  name: string;
  previewUrl: string;
  status?: ProductStatus;
  subtitle?: string;
  defaultSurface?: LogoSurface;
  onExport?: () => void;
}) {
  const [surface, setSurface] = useState<LogoSurface>(defaultSurface);

  return (
    <article className="ui-logo-tile">
      <div className="ui-logo-preview" data-surface={surface}>
        <img src={previewUrl} alt={name} />
      </div>
      <div className="ui-logo-body">
        <div className="ui-logo-title-row">
          <div style={{ minWidth: 0 }}>
            <h3 className="title-4" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              {name}
            </h3>
            {subtitle ? <p className="caption-5">{subtitle}</p> : null}
          </div>
          <StatusBadge status={status} />
        </div>
        <div className="ui-logo-controls">
          <div className="ui-surface-switch" role="group" aria-label={uiCopy.logoTile.surfaceGroupLabel}>
            {(["checker", "light", "dark"] as const).map((option) => (
              <button
                key={option}
                type="button"
                aria-pressed={surface === option}
                onClick={() => setSurface(option)}
              >
                {uiCopy.logoTile.surfaces[option]}
              </button>
            ))}
          </div>
          {onExport ? (
            <Button type="button" size="small" variant="outlined" onClick={onExport}>
              <DownloadSimpleIcon size={15} aria-hidden="true" />
              {uiCopy.logoTile.exportAction}
            </Button>
          ) : null}
        </div>
      </div>
    </article>
  );
}
