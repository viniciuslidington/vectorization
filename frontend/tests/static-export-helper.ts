import type { Page } from "@playwright/test";
import { stat, readFile } from "node:fs/promises";
import { extname, normalize, resolve } from "node:path";

const OUT_DIR = resolve(process.cwd(), "out");

const MIME_TYPES: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".txt": "text/plain; charset=utf-8",
  ".xml": "application/xml; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".png": "image/png",
  ".svg": "image/svg+xml",
};

async function findStaticFile(pathname: string): Promise<{ path: string; contentType: string } | null> {
  const clean = pathname.replace(/^\/+/, "");
  const candidates = clean === ""
    ? ["index.html"]
    : [clean, `${clean}.html`, `${clean}/index.html`];

  for (const candidate of candidates) {
    const abs = resolve(OUT_DIR, normalize(candidate));
    if (!abs.startsWith(OUT_DIR)) continue;
    try {
      const info = await stat(abs);
      if (info.isFile()) {
        const ext = extname(abs);
        return { path: abs, contentType: MIME_TYPES[ext] ?? "application/octet-stream" };
      }
    } catch {
      // try next candidate
    }
  }
  return null;
}

/**
 * Serves static files from `frontend/out` for routes that `logo-vectorize-api`
 * does not mount directly (e.g. /entrar, /cadastro, /app/*, /robots.txt, /sitemap.xml).
 */
export async function mountStaticExport(page: Page) {
  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());

    if (
      url.hostname !== "127.0.0.1" &&
      url.hostname !== "localhost"
    ) {
      await route.continue();
      return;
    }

    const { pathname } = url;
    if (
      pathname === "/" ||
      pathname === "/mesa" ||
      pathname === "/icon.png" ||
      pathname.startsWith("/_next/") ||
      pathname.startsWith("/v1/") ||
      pathname.startsWith("/v2/")
    ) {
      await route.continue();
      return;
    }

    const match = await findStaticFile(pathname);
    if (!match) {
      await route.continue();
      return;
    }

    const body = await readFile(match.path);
    await route.fulfill({
      status: 200,
      contentType: match.contentType,
      body,
    });
  });
}
