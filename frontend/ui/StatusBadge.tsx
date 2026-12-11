import {
  ArchiveIcon,
  CheckCircleIcon,
  ClockIcon,
  WarningCircleIcon,
  XCircleIcon,
} from "@phosphor-icons/react/ssr";
import { commonCopy } from "../content/common.pt-BR";

export type ProductStatus =
  | "approved"
  | "review"
  | "needs_review"
  | "failed"
  | "processing"
  | "queued"
  | "running"
  | "ready"
  | "archived"
  | "cancelled";

type Tone = "success" | "warning" | "error" | "info" | "neutral";

const TONE_MAP: Record<ProductStatus, Tone> = {
  approved: "success",
  ready: "success",
  review: "warning",
  needs_review: "warning",
  failed: "error",
  processing: "info",
  queued: "info",
  running: "info",
  archived: "neutral",
  cancelled: "neutral",
};

function StatusIcon({ tone }: { tone: Tone }) {
  if (tone === "success") return <CheckCircleIcon size={14} weight="bold" aria-hidden="true" />;
  if (tone === "warning") return <WarningCircleIcon size={14} weight="bold" aria-hidden="true" />;
  if (tone === "error") return <XCircleIcon size={14} weight="bold" aria-hidden="true" />;
  if (tone === "info") return <ClockIcon size={14} weight="bold" aria-hidden="true" />;
  return <ArchiveIcon size={14} weight="bold" aria-hidden="true" />;
}

export function StatusBadge({
  status,
  label,
}: {
  status: ProductStatus;
  label?: string;
}) {
  const tone = TONE_MAP[status];
  const text = label ?? commonCopy.status[status];
  return (
    <span className="ui-status-badge" data-tone={tone}>
      <StatusIcon tone={tone} />
      <span>{text}</span>
    </span>
  );
}
