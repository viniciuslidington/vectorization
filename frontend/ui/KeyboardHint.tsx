import type { ReactNode } from "react";

export function KeyboardHint({
  keys,
  label,
}: {
  keys: string[];
  label?: ReactNode;
}) {
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: "0.375rem" }}>
      <span style={{ display: "inline-flex", alignItems: "center", gap: "0.25rem" }}>
        {keys.map((key, index) => (
          <kbd key={`${key}-${index}`} className="ui-kbd">
            {key}
          </kbd>
        ))}
      </span>
      {label ? <span className="caption-2">{label}</span> : null}
    </span>
  );
}
