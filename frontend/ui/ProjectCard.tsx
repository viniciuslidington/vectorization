"use client";

import IconButton from "@mui/material/IconButton";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Link from "next/link";
import { DotsThreeVerticalIcon, FolderOpenIcon } from "@phosphor-icons/react/ssr";
import { useState } from "react";
import { uiCopy } from "../content/ui.pt-BR";

export function ProjectCard({
  id,
  name,
  documentCount,
  assetCount,
  updatedAt,
  thumbnailUrl,
  onRename,
  onDelete,
}: {
  id: string;
  name: string;
  documentCount: number;
  assetCount: number;
  updatedAt: string;
  thumbnailUrl?: string | null;
  onRename?: (id: string) => void;
  onDelete?: (id: string) => void;
}) {
  const [anchorEl, setAnchorEl] = useState<HTMLElement | null>(null);
  const href = `/app/projeto?id=${encodeURIComponent(id)}`;
  const formattedDate = new Intl.DateTimeFormat("pt-BR", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  }).format(new Date(updatedAt));
  const hasMenu = Boolean(onRename || onDelete);

  return (
    <article className="ui-project-card">
      <Link href={href} className="ui-project-thumb" data-empty={!thumbnailUrl} aria-label={`${uiCopy.projectCard.open}: ${name}`}>
        {thumbnailUrl ? (
          <img src={thumbnailUrl} alt={name} />
        ) : (
          <FolderOpenIcon size={18} aria-hidden="true" />
        )}
      </Link>
      <div className="ui-project-body">
        <div className="ui-project-head">
          <Link href={href} className="ui-project-link">
            {name}
          </Link>
          {hasMenu ? (
            <>
              <IconButton
                size="small"
                aria-label={`Ações de ${name}`}
                onClick={(event) => setAnchorEl(event.currentTarget)}
              >
                <DotsThreeVerticalIcon size={18} aria-hidden="true" />
              </IconButton>
              <Menu
                anchorEl={anchorEl}
                open={Boolean(anchorEl)}
                onClose={() => setAnchorEl(null)}
              >
                {onRename ? (
                  <MenuItem
                    onClick={() => {
                      setAnchorEl(null);
                      onRename(id);
                    }}
                  >
                    {uiCopy.projectCard.rename}
                  </MenuItem>
                ) : null}
                {onDelete ? (
                  <MenuItem
                    onClick={() => {
                      setAnchorEl(null);
                      onDelete(id);
                    }}
                  >
                    {uiCopy.projectCard.delete}
                  </MenuItem>
                ) : null}
              </Menu>
            </>
          ) : null}
        </div>
        <div className="ui-project-meta tabular-nums">
          <span>{uiCopy.projectCard.logosCount(assetCount)}</span>
          <span>{uiCopy.projectCard.documentsCount(documentCount)}</span>
          <span>{formattedDate}</span>
        </div>
      </div>
    </article>
  );
}
