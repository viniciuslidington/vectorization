"use client";

import Collapse from "@mui/material/Collapse";
import { CaretDownIcon, CaretUpIcon } from "@phosphor-icons/react/ssr";
import { useId, useState } from "react";
import type { ReactNode } from "react";
import { uiCopy } from "../content/ui.pt-BR";

export function Disclosure({
  label = uiCopy.disclosure.showAdvanced,
  defaultOpen = false,
  open: controlledOpen,
  onOpenChange,
  children,
}: {
  label?: string;
  defaultOpen?: boolean;
  open?: boolean;
  onOpenChange?: (nextOpen: boolean) => void;
  children: ReactNode;
}) {
  const [internalOpen, setInternalOpen] = useState(defaultOpen);
  const open = controlledOpen ?? internalOpen;
  const panelId = useId();

  function toggle() {
    const next = !open;
    if (controlledOpen === undefined) setInternalOpen(next);
    onOpenChange?.(next);
  }

  return (
    <div className="ui-disclosure">
      <button
        type="button"
        className="ui-disclosure-trigger"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={toggle}
      >
        <span>{label}</span>
        {open ? <CaretUpIcon size={16} aria-hidden="true" /> : <CaretDownIcon size={16} aria-hidden="true" />}
      </button>
      <Collapse in={open} timeout={0}>
        <div id={panelId} className="ui-disclosure-body">
          {children}
        </div>
      </Collapse>
    </div>
  );
}
