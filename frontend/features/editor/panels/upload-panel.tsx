import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import { UploadSimpleIcon } from "@phosphor-icons/react/ssr";
import { useRef, useState } from "react";
import type { RefObject } from "react";

export function UploadPanel({ inputRef, onChoose, disabled, busy }: { inputRef: RefObject<HTMLInputElement | null>; onChoose: (file: File) => void; disabled: boolean; busy: boolean }) {
  const dragDepth = useRef(0);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState("");

  function choose(file: File) {
    setError("");
    onChoose(file);
  }

  return <section className="upload-page" aria-label="Enviar documento">
    <div className="upload-intro">
      <h2 className="heading-3">Novo arquivo</h2>
      <p className="body-3">Envie seu logo ou um documento com várias marcas. Escolha o que vetorizar na próxima etapa.</p>
    </div>
    <Paper className="empty-canvas" aria-busy={busy}>
      <div className="empty-card" data-dragging={dragging && !disabled}
        onDragEnter={(event) => {
          if (!event.dataTransfer.types.includes("Files")) return;
          event.preventDefault();
          dragDepth.current += 1;
          setDragging(true);
        }}
        onDragOver={(event) => {
          event.preventDefault();
          event.dataTransfer.dropEffect = disabled ? "none" : "copy";
        }}
        onDragLeave={() => {
          dragDepth.current = Math.max(0, dragDepth.current - 1);
          if (!dragDepth.current) setDragging(false);
        }}
        onDrop={(event) => {
          event.preventDefault();
          dragDepth.current = 0;
          setDragging(false);
          if (disabled || !event.dataTransfer.files.length) return;
          if (event.dataTransfer.files.length !== 1) {
            setError("Envie um arquivo por vez.");
            return;
          }
          choose(event.dataTransfer.files[0]);
        }}>
        <span className="upload-icon"><UploadSimpleIcon aria-hidden="true" size={28} weight="regular" /></span>
        <h3 className="title-3">Arraste um arquivo até aqui</h3>
        <p className="caption-2">PDF, PNG, JPEG ou WebP</p>
        <Button component="label" variant="contained" size="large" tabIndex={-1} role={undefined}
          className="file-picker" data-disabled={disabled}>
          <span>{busy ? "Inspecionando…" : "Escolher arquivo"}</span>
          <input ref={inputRef} type="file" accept=".pdf,.png,.jpg,.jpeg,.webp" disabled={disabled} onChange={(event) => {
            const file = event.currentTarget.files?.[0];
            event.currentTarget.value = "";
            if (file) choose(file);
          }} />
        </Button>
        {error && <p role="alert" className="caption-2 limit-message">{error}</p>}
      </div>
    </Paper>
  </section>;
}
