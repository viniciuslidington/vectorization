import { apiBaseUrl } from "../../lib/api/client";

export function resolveApiMediaUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  if (url.startsWith("http") || url.startsWith("blob:") || url.startsWith("data:")) return url;
  return `${apiBaseUrl()}${url}`;
}
