import Select from "@mui/material/Select";
import Paper from "@mui/material/Paper";
import Button from "@mui/material/Button";
import OutlinedInput from "@mui/material/OutlinedInput";
import { CornersInIcon, ScissorsIcon } from "@phosphor-icons/react/ssr";
import { useId } from "react";
import type { Background, Region } from "../../../lib/api";
import { backgroundOptions } from "./labels";

const backgroundHelp: Record<Background, string> = {
  preserve: "Mantém o fundo que faz parte da região, como o branco de um JPEG.",
  transparent: "Tenta deixar o fundo transparente. Se o motor não conseguir separá-lo do logo, a região fica em revisão.",
  needs_review: "Marca o fundo para revisão e impede a aprovação automática da região.",
};

export function AdjustmentPanel({ region, number, busy, values, pendingBounds, editBound, adjust, split, background, useWholeImage, confirmCrop }: {
  region?: Region; number: number; busy: boolean; values: string[]; pendingBounds: boolean;
  editBound: (index: number, value: string) => void; adjust: () => void;
  split: (direction: "horizontal" | "vertical") => void; background: (value: Background) => void;
  useWholeImage?: () => void;
  confirmCrop?: () => void;
}) {
  const backgroundHelpId = useId();
  return <Paper component="aside" className="panel adjust-panel" aria-label="Ajuste da região">
    <div className="panel-head"><h2 className="title-3">Ajuste da região</h2>
      {region ? <span className="region-context caption-4">Região {number}</span> : <CornersInIcon aria-hidden="true" size={18} />}</div>
    {region ? <div className="adjust-content">
      <form onSubmit={(event) => { event.preventDefault(); adjust(); }}>
        <fieldset className="crop-controls" disabled={busy}>
          <legend className="title-4">Limites do recorte</legend>
          {confirmCrop && <Button type="button" variant="outlined" disabled={pendingBounds} onClick={confirmCrop}>Confirmar recorte</Button>}
          {useWholeImage && <Button type="button" variant="outlined" onClick={useWholeImage}>Usar imagem inteira</Button>}
          <p className="caption-5">Ajuste os limites em porcentagem da página.</p>
          <div className="coordinates">
            {["Esquerda", "Topo", "Direita", "Base"].map((label, index) => <label key={label} className="caption-4">{label}
              <OutlinedInput fullWidth type="number" name={`bound-${index}`} required value={values[index]}
                inputProps={{ step: "any", min: 0, max: 100, autoComplete: "off" }}
                onChange={(event) => editBound(index, event.target.value)} />
            </label>)}
          </div>
          <Button variant="outlined" type="submit">Aplicar limites</Button>
          {pendingBounds && <p className="caption-5" role="status">Os limites serão aplicados ao salvar ou processar.</p>}
        </fieldset>
      </form>
      <div className="split-actions">
        <Button variant="text" type="button" onClick={() => split("vertical")} disabled={busy || pendingBounds}><ScissorsIcon aria-hidden="true" size={16} /> Dividir em colunas</Button>
        <Button variant="text" type="button" onClick={() => split("horizontal")} disabled={busy || pendingBounds}><ScissorsIcon aria-hidden="true" size={16} /> Dividir em linhas</Button>
      </div>
      <div className="background-select">
        <label className="background-select caption-4">Fundo da região
          <Select native value={region.background} disabled={busy} inputProps={{ "aria-describedby": backgroundHelpId }}
            onChange={(event) => background(event.target.value as Background)}>
            {backgroundOptions.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </Select>
        </label>
        <p id={backgroundHelpId} className="caption-5">{backgroundHelp[region.background]}</p>
      </div>
    </div> : <p className="panel-empty caption-2">Selecione uma região para ajustar os limites.</p>}
  </Paper>;
}
