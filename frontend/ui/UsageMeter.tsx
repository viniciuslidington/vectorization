import LinearProgress from "@mui/material/LinearProgress";

export function UsageMeter({
  label,
  used,
  limit,
  unit = "",
  hint,
}: {
  label: string;
  used: number;
  limit: number;
  unit?: string;
  hint?: string;
}) {
  const safeLimit = Math.max(1, limit);
  const ratio = Math.min(100, Math.max(0, Math.round((used / safeLimit) * 100)));
  const color = ratio >= 100 ? "error" : ratio >= 80 ? "warning" : "primary";

  return (
    <div className="ui-usage-meter">
      <div className="ui-usage-meter-head">
        <span className="caption-1">{label}</span>
        <span className="caption-2 tabular-nums">
          {used}
          {unit ? ` ${unit}` : ""} / {limit}
          {unit ? ` ${unit}` : ""}
        </span>
      </div>
      <LinearProgress
        variant="determinate"
        value={ratio}
        color={color}
        aria-label={label}
      />
      {hint ? <span className="caption-5">{hint}</span> : null}
    </div>
  );
}
