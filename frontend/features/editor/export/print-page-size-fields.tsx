import OutlinedInput from "@mui/material/OutlinedInput";
import Select from "@mui/material/Select";
import { isPrintDimension, millimeters, paperSizes, sizeLabel } from "./print-size";
import type { PageSizeInput } from "./print-size";

export function PrintPageSizeFields({ size, label, busy, hint, change }: {
  size: PageSizeInput;
  label: string;
  busy: boolean;
  hint: string;
  change: (size: PageSizeInput) => void;
}) {
  return <>
    <label className="caption-4">{label}
      <Select native value={size.paper} disabled={busy} onChange={(event) => change({ ...size, paper: event.target.value })}>
        {paperSizes.map(({ id, name, widthMm, heightMm }) =>
          <option key={id} value={id}>{name} · {sizeLabel(widthMm, heightMm)}</option>
        )}
        <option value="custom">Personalizado</option>
      </Select>
    </label>
    {size.paper === "custom" && <div className="print-dimensions">
      <label className="caption-4">Largura em cm
        <OutlinedInput type="number" value={size.width} disabled={busy} error={!isPrintDimension(millimeters(size.width))}
          inputProps={{ min: 1, max: 200, step: 0.1, "aria-describedby": hint }}
          onChange={(event) => change({ ...size, width: event.target.value })} />
      </label>
      <label className="caption-4">Altura em cm
        <OutlinedInput type="number" value={size.height} disabled={busy} error={!isPrintDimension(millimeters(size.height))}
          inputProps={{ min: 1, max: 200, step: 0.1, "aria-describedby": hint }}
          onChange={(event) => change({ ...size, height: event.target.value })} />
      </label>
    </div>}
  </>;
}
