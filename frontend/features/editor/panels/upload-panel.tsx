import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import { FileImageIcon } from "@phosphor-icons/react/ssr";
import type { RefObject } from "react";

export function UploadPanel({ inputRef, onChoose, disabled, busy }: { inputRef: RefObject<HTMLInputElement | null>; onChoose: (file: File) => void; disabled: boolean; busy: boolean }) {
  return <Paper component="section" className="empty-canvas" aria-label="Enviar documento">
    <div className="empty-card">
      <span className="upload-icon"><FileImageIcon aria-hidden="true" size={32} weight="light" /></span>
      <h2 className="heading-5">Abra um arquivo para começar</h2>
      <p className="body-3">PDF, PNG, JPEG ou WebP</p>
      <Button component="label" variant="contained" size="large" tabIndex={-1} role={undefined}
        className="file-picker" data-disabled={disabled}>
        <span>{busy ? "Inspecionando…" : "Escolher arquivo"}</span>
        <input ref={inputRef} type="file" accept=".pdf,.png,.jpg,.jpeg,.webp" disabled={disabled} onChange={(event) => {
          const file = event.currentTarget.files?.[0];
          event.currentTarget.value = "";
          if (file) onChoose(file);
        }} />
      </Button>
    </div>
  </Paper>;
}
