const ALLOWED_PREFIXES = ["/app", "/mesa"] as const;

/**
 * Validates and normalizes `?voltar=` return paths so login/signup redirects
 * never perform open redirects to external origins or unsafe schemes.
 */
export function sanitizeReturnTo(raw: string | null | undefined, fallback = "/app"): string {
  if (!raw) return fallback;
  const trimmed = raw.trim();
  if (!trimmed.startsWith("/") || trimmed.startsWith("//") || trimmed.startsWith("/\\")) {
    return fallback;
  }
  try {
    const parsed = new URL(trimmed, "https://vetoriza.local");
    if (parsed.origin !== "https://vetoriza.local") return fallback;
    const normalized = `${parsed.pathname}${parsed.search}${parsed.hash}`;
    const isAllowed = ALLOWED_PREFIXES.some(
      (prefix) => parsed.pathname === prefix || parsed.pathname.startsWith(`${prefix}/`),
    );
    return isAllowed ? normalized : fallback;
  } catch {
    return fallback;
  }
}

export function buildLoginRedirectUrl(currentPathWithSearch: string): string {
  const safeTarget = sanitizeReturnTo(currentPathWithSearch, "/app");
  return `/entrar?voltar=${encodeURIComponent(safeTarget)}`;
}
