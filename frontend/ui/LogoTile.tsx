"use client";

import Button from "@mui/material/Button";
import { DownloadSimpleIcon } from "@phosphor-icons/react/ssr";
import { useState } from "react";
import { uiCopy } from "../content/ui.pt-BR";
import { StatusBadge } from "./StatusBadge";
import type { ProductStatus } from "./StatusBadge";
import { SurfaceSwitch } from "./SurfaceSwitch";
import type { LogoSurface } from "./SurfaceSwitch";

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
        <div className="ui-logo-copy">
          <h3 className="title-4">{name}</h3>
          {subtitle ? <p className="caption-5">{subtitle}</p> : null}
        </div>
        {/* Approved is the normal state of a saved logo, so only exceptions are called out. */}
        {status !== "approved" ? <StatusBadge status={status} /> : null}
      </div>
      <div className="ui-logo-controls">
        <SurfaceSwitch value={surface} onChange={setSurface} />
        {onExport ? (
          <Button type="button" variant="outlined" onClick={onExport}>
            <DownloadSimpleIcon size={16} aria-hidden="true" />
            {uiCopy.logoTile.exportAction}
          </Button>
        ) : null}
      </div>
    </article>
  );
}
