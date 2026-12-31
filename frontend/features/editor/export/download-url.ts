import { apiBaseUrl } from "../../../lib/api/client";

export async function downloadFromUrl(url: string, filename?: string): Promise<void> {
  const resolved = url.startsWith("http") || url.startsWith("blob:") ? url : `${apiBaseUrl()}${url}`;
  const isSameOrApi = resolved.startsWith("/") || (apiBaseUrl() !== "" && resolved.startsWith(apiBaseUrl())) || (typeof window !== "undefined" && resolved.startsWith(window.location.origin));
  const response = await globalThis.fetch(resolved, {
    credentials: isSameOrApi ? "include" : "omit",
  });
  if (!response.ok) {
    throw new Error(`Falha ao baixar arquivo (${response.status}).`);
  }
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  if (filename) anchor.download = filename;
  anchor.rel = "noopener";
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 10_000);
}
