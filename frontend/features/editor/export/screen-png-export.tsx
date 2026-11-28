import Button from "@mui/material/Button";
import OutlinedInput from "@mui/material/OutlinedInput";
import { useId, useState } from "react";
import { MAX_PNG_SIDE } from "./download";
import type { ImageSize } from "./download";

export function ScreenPngExport({ ratio, busy, download }: { ratio: number; busy: boolean; download: (size: ImageSize) => void }) {
  const hint = useId();
  const [input, setInput] = useState<{ axis: "width" | "height"; value: string }>({
    axis: ratio >= 1 ? "width" : "height", value: "1024",
  });
  const pixels = Number(input.value);
  const whole = Number.isInteger(pixels) && pixels >= 1;
  const width = input.axis === "width" ? pixels : Math.max(1, Math.round(pixels * ratio));
  const height = input.axis === "height" ? pixels : Math.max(1, Math.round(pixels / ratio));
  const valid = whole && Math.max(width, height) <= MAX_PNG_SIDE;

  return <form className="png-export" aria-label="Exportação em PNG" noValidate onSubmit={(event) => {
    event.preventDefault();
    if (valid && !busy) download({ width, height });
  }}>
    <div className="png-size">
      <label className="caption-4">Largura em px
        <OutlinedInput type="number" error={input.axis === "width" && !valid} disabled={busy}
          inputProps={{ min: 1, max: MAX_PNG_SIDE, step: 1, "aria-describedby": hint }}
          value={input.axis === "width" ? input.value : whole && Number.isFinite(width) ? width : ""}
          onChange={(event) => setInput({ axis: "width", value: event.target.value })} />
      </label>
      <label className="caption-4">Altura em px
        <OutlinedInput type="number" error={input.axis === "height" && !valid} disabled={busy}
          inputProps={{ min: 1, max: MAX_PNG_SIDE, step: 1, "aria-describedby": hint }}
          value={input.axis === "height" ? input.value : whole && Number.isFinite(height) ? height : ""}
          onChange={(event) => setInput({ axis: "height", value: event.target.value })} />
      </label>
      <Button type="submit" variant="outlined" disabled={busy || !valid}>Baixar PNG</Button>
    </div>
    <p id={hint} className="caption-2" aria-live="polite">{valid
      ? "Escolha um lado em pixels. O outro acompanha a proporção do logo."
      : `Use pixels inteiros, com cada lado entre 1 e ${MAX_PNG_SIDE} px.`}</p>
  </form>;
}
