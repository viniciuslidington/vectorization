import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import { FileArrowUpIcon, FilePdfIcon, FileSvgIcon, ImageSquareIcon } from "@phosphor-icons/react/ssr";
import { useState } from "react";
import type { RefObject } from "react";

const outputs = [
  { name: "SVG", purpose: "Editar curvas", Icon: FileSvgIcon },
  { name: "PDF", purpose: "Imprimir", Icon: FilePdfIcon },
  { name: "PNG", purpose: "Usar em tela", Icon: ImageSquareIcon },
] as const;

export function UploadPanel({ inputRef, onChoose, disabled, busy }: {
  inputRef: RefObject<HTMLInputElement | null>;
  onChoose: (file: File) => void;
  disabled: boolean;
  busy: boolean;
}) {
  const [dragging, setDragging] = useState(false);
  const [dropError, setDropError] = useState("");

  function choose(files: FileList | null) {
    if (disabled || !files?.length) return;
    if (files.length > 1) {
      setDropError("Envie um arquivo por vez.");
      return;
    }
    setDropError("");
    onChoose(files[0]);
  }

  return <Paper component="section" className="empty-canvas" aria-label="Enviar documento">
    <div className="upload-intro">
      <h2>Abra um arquivo para começar</h2>
      <p className="body-3">Envie um PDF ou imagem, revise as regiões detectadas e escolha como exportar cada logo.</p>
    </div>

    <div className="empty-card" data-dragging={dragging && !disabled}
      onDragOver={(event) => {
        if (!event.dataTransfer.types.includes("Files")) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = disabled ? "none" : "copy";
        if (!disabled) setDragging(true);
      }}
      onDragLeave={(event) => {
        if (event.relatedTarget instanceof Node && event.currentTarget.contains(event.relatedTarget)) return;
        setDragging(false);
      }}
      onDrop={(event) => {
        event.preventDefault();
        setDragging(false);
        choose(event.dataTransfer.files);
      }}>
      <span className="upload-icon"><FileArrowUpIcon aria-hidden="true" size={33} weight="duotone" /></span>
      <p className="title-3">Arraste e solte aqui</p>
      <p className="caption-2">PDF, PNG, JPEG ou WebP</p>
      <Button component="label" variant="contained" size="large" tabIndex={-1} role={undefined}
        className="file-picker" data-disabled={disabled}>
        <span>{busy ? "Inspecionando…" : "Escolher arquivo"}</span>
        <input ref={inputRef} name="source-file" type="file" accept=".pdf,.png,.jpg,.jpeg,.webp" disabled={disabled}
          onChange={(event) => {
            choose(event.currentTarget.files);
            event.currentTarget.value = "";
          }} />
      </Button>
      {dropError && <p role="alert" className="upload-error caption-2">{dropError}</p>}
    </div>

    <ul className="upload-formats" aria-label="Formatos de exportação">
      {outputs.map(({ name, purpose, Icon }) => <li key={name}>
        <Icon size={21} aria-hidden="true" />
        <span className="caption-1">{name}</span>
        <span className="caption-5">{purpose}</span>
      </li>)}
    </ul>
  </Paper>;
}
