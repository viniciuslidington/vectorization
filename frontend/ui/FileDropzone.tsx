"use client";

import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import { FileArrowUpIcon } from "@phosphor-icons/react/ssr";
import { useId, useState } from "react";
import { uiCopy } from "../content/ui.pt-BR";

const ALLOWED_EXTENSIONS = new Set(["pdf", "png", "jpg", "jpeg", "webp"]);
const DEFAULT_MAX_BYTES = 25 * 1024 * 1024;

export function FileDropzone({
  title = uiCopy.dropzone.defaultTitle,
  subtitle = uiCopy.dropzone.defaultSubtitle,
  buttonLabel = uiCopy.dropzone.defaultButton,
  disabled = false,
  busy = false,
  maxBytes = DEFAULT_MAX_BYTES,
  onSelectFile,
}: {
  title?: string;
  subtitle?: string;
  buttonLabel?: string;
  disabled?: boolean;
  busy?: boolean;
  maxBytes?: number;
  onSelectFile: (file: File) => void;
}) {
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState("");
  const inputId = useId();

  function validateAndEmit(files: FileList | null) {
    if (disabled || busy || !files || files.length === 0) return;
    if (files.length > 1) {
      setError(uiCopy.dropzone.singleFileError);
      return;
    }
    const file = files[0];
    const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
    if (!ALLOWED_EXTENSIONS.has(ext)) {
      setError(uiCopy.dropzone.invalidTypeError);
      return;
    }
    if (file.size > maxBytes) {
      setError(uiCopy.dropzone.tooLargeError);
      return;
    }
    setError("");
    onSelectFile(file);
  }

  return (
    <div
      className="ui-dropzone"
      data-dragging={dragging && !disabled}
      onDragOver={(event) => {
        if (!event.dataTransfer.types.includes("Files")) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = disabled ? "none" : "copy";
        if (!disabled) setDragging(true);
      }}
      onDragLeave={(event) => {
        if (event.relatedTarget instanceof Node && event.currentTarget.contains(event.relatedTarget)) {
          return;
        }
        setDragging(false);
      }}
      onDrop={(event) => {
        event.preventDefault();
        setDragging(false);
        validateAndEmit(event.dataTransfer.files);
      }}
    >
      <span className="ui-dropzone-icon" aria-hidden="true">
        <FileArrowUpIcon size={28} weight="duotone" />
      </span>
      <div style={{ display: "grid", gap: "0.25rem" }}>
        <p className="title-3">{title}</p>
        <p className="caption-2">{subtitle}</p>
      </div>
      <Button
        component="label"
        htmlFor={inputId}
        variant="contained"
        size="large"
        tabIndex={-1}
        role={undefined}
        className="ui-dropzone-picker"
        disabled={disabled || busy}
      >
        <span>{buttonLabel}</span>
        <input
          id={inputId}
          type="file"
          accept=".pdf,.png,.jpg,.jpeg,.webp"
          disabled={disabled || busy}
          onChange={(event) => {
            validateAndEmit(event.currentTarget.files);
            event.currentTarget.value = "";
          }}
        />
      </Button>
      {error ? <Alert severity="error">{error}</Alert> : null}
    </div>
  );
}
